"""Run one trial in a disposable guest through Inspect's sandbox extension API.

A provider says which commands its tool needs. This base owns the lifecycle: a new guest for each
sample, the workspace copy in and out, the network evidence, and the delete on each exit path.
The guest gets only the staged workspace. Nothing from the host environment goes into it.
"""

import abc
import re
import secrets
import shlex
import shutil
import subprocess
import sys
import tempfile
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, ClassVar, Self, override

import anyio
from anyio.abc import ByteReceiveStream, Process
from anyio.lowlevel import checkpoint_if_cancelled
from inspect_ai.util import (
    ExecResult,
    OutputLimitExceededError,
    SandboxEnvironment,
    SandboxEnvironmentConfigType,
    SandboxEnvironmentLimits,
    SandboxUnavailableError,
    SandboxUserUnsupportedError,
)
from pydantic import BaseModel, ConfigDict

from dotfiles_eval.record import DeniedRequest

GUEST_ROOT = "/tmp/eval"  # noqa: S108 -- a path in the disposable guest, not on the host
GUEST_WORKSPACE = f"{GUEST_ROOT}/workspace"
CREATE_TIMEOUT = 600
STEP_TIMEOUT = 120


# Gets the error of a guest that did not start. Inspect does not log that error if the retry does not run.
on_start_error: ContextVar[Callable[[Exception], None] | None] = ContextVar("on_start_error", default=None)


class GuestError(SandboxUnavailableError):
    """The guest or its tool failed, so the trial cannot show the behavior of the agent."""


class GuestConfig(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    # The host run directory. It has the staged `workspace/`.
    run_dir: str


@dataclass(frozen=True)
class Completed:
    code: int
    stdout: bytes
    stderr: bytes


async def run_host(
    argv: list[str],
    *,
    stdin: bytes | None = None,
    stdout: Path | None = None,
    stderr: Path | None = None,
    timeout: float = STEP_TIMEOUT,
    limit: int | None = None,
) -> Completed:
    """Run a guest tool on the host. A cancel or a timeout kills it.

    With `limit`, the output stays in memory, and more bytes than that on one stream are a guest error.

    The tool gets its own session, so Ctrl-C reaches only this process, which then cleans up.
    It has no terminal and does not get the input of this process, so it cannot prompt or wait for the user.
    """
    if limit is not None:
        return await _run_limited(argv, timeout, limit)
    with tempfile.TemporaryDirectory(prefix="dotfiles-eval-io.") as scratch:
        out = stdout or Path(scratch) / "stdout"
        err = stderr or Path(scratch) / "stderr"
        with out.open("wb") as out_file, err.open("wb") as err_file:
            try:
                with anyio.fail_after(timeout):
                    has_input = bool(stdin)
                    done = await anyio.run_process(
                        argv,
                        input=stdin if has_input else None,
                        # Without input, `run_process` would give the tool the input of this process.
                        stdin=None if has_input else subprocess.DEVNULL,
                        stdout=out_file,
                        stderr=err_file,
                        check=False,
                        start_new_session=True,
                    )
            except TimeoutError:
                raise
            except (OSError, anyio.BrokenResourceError) as error:
                raise GuestError(f"Cannot run {argv[0]}: {error}") from error
        return Completed(done.returncode, out.read_bytes(), err.read_bytes())


async def _run_limited(argv: list[str], timeout: float, limit: int) -> Completed:
    output = (bytearray(), bytearray())
    too_much = False

    async def read(process: Process, stream: ByteReceiveStream, part: bytearray) -> None:
        nonlocal too_much
        async for chunk in stream:
            part += chunk
            if len(part) > limit:
                too_much = True
                process.kill()
                return

    try:
        with anyio.fail_after(timeout):
            async with await anyio.open_process(argv, stdin=subprocess.DEVNULL, start_new_session=True) as process:
                async with anyio.create_task_group() as readers:
                    for stream, part in zip((process.stdout, process.stderr), output, strict=True):
                        assert stream is not None
                        readers.start_soon(read, process, stream, part)
                code = await process.wait()
    except TimeoutError:
        raise
    except OSError as error:
        raise GuestError(f"Cannot run {argv[0]}: {error}") from error
    if too_much:
        raise GuestError(f"{argv[0]} printed more than {limit} bytes")
    return Completed(code, bytes(output[0]), bytes(output[1]))


class GuestEnvironment[C: GuestConfig](SandboxEnvironment):
    boundary: ClassVar[str]
    config_type: ClassVar[type[GuestConfig]]
    # File name in the run directory for the raw network evidence.
    evidence_name: ClassVar[str]
    # Exit codes that mean the tool could not run the command at all.
    unavailable_codes: ClassVar[frozenset[int]] = frozenset()
    live: ClassVar[dict[str, GuestEnvironment[Any]]] = {}

    def __init__(self, config: C) -> None:
        super().__init__()
        self.config = config
        # OpenShell permits 19 characters.
        self.name = f"eval-{secrets.token_hex(6)}"
        self.version: str | None = None
        # Gets the network evidence. The trial sets it to its own directory.
        self.evidence_dir = Path(config.run_dir)
        # Goes before the agent command, for example to change its `PATH`.
        self.agent_prefix: list[str] = []
        self._created = False
        self._denied: list[DeniedRequest] | None = None

    # What a provider supplies.

    @abc.abstractmethod
    def version_argv(self) -> list[str]: ...

    @abc.abstractmethod
    def create_argv(self) -> list[str]: ...

    @abc.abstractmethod
    def exec_argv(
        self, cmd: list[str], *, cwd: str | None, env: dict[str, str], stdin: bool, login_shell: bool
    ) -> list[str]: ...

    @abc.abstractmethod
    def delete_argv(self) -> list[str]: ...

    @abc.abstractmethod
    def list_argv(self) -> list[str]:
        """Print the name of each guest on its own line."""

    @abc.abstractmethod
    def evidence_argv(self) -> list[str]: ...

    @abc.abstractmethod
    def parse_denied(self, data: bytes) -> list[DeniedRequest] | None: ...

    @abc.abstractmethod
    async def upload(self, workspace: Path) -> None:
        """Copy the staged workspace to `GUEST_WORKSPACE`."""

    @abc.abstractmethod
    async def download(self, directory: Path) -> None:
        """Copy `GUEST_WORKSPACE` to `directory/workspace` and keep links as links."""

    # Commands.

    async def command(
        self,
        cmd: list[str],
        *,
        cwd: str | None = None,
        env: dict[str, str] | None = None,
        stdin: bytes | None = None,
        stdout: Path | None = None,
        stderr: Path | None = None,
        timeout: float = STEP_TIMEOUT,
        login_shell: bool = True,
        limit: int | None = None,
    ) -> Completed:
        """Run a command in the guest."""
        argv = self.exec_argv(cmd, cwd=cwd, env=env or {}, stdin=stdin is not None, login_shell=login_shell)
        done = await run_host(argv, stdin=stdin, stdout=stdout, stderr=stderr, timeout=timeout, limit=limit)
        if done.code in self.unavailable_codes:
            detail = done.stderr.decode(errors="replace").strip()
            raise GuestError(f"{self.boundary} could not run a command in {self.name} (exit {done.code}): {detail}")
        return done

    async def checked(self, argv: list[str], *, timeout: float = STEP_TIMEOUT) -> Completed:
        """Run a step that the trial needs. A failure is a runner error."""
        try:
            done = await run_host(argv, timeout=timeout)
        except TimeoutError as error:
            raise GuestError(f"{shlex.join(argv)} did not finish in {timeout} seconds") from error
        if done.code:
            detail = (done.stderr or done.stdout).decode(errors="replace").strip()
            raise GuestError(f"{shlex.join(argv)} exited with status {done.code}: {detail}")
        return done

    async def output(self, cmd: list[str]) -> str:
        """Return the last line that a command prints, for example a version."""
        done = await self.command(cmd)
        lines = done.stdout.decode(errors="replace").strip().splitlines()
        if done.code or not lines:
            raise GuestError(f"{shlex.join(cmd)} failed in {self.name} with status {done.code}")
        return lines[-1]

    # Lifecycle.

    async def _start(self) -> None:
        printed = (await self.checked(self.version_argv())).stdout.decode(errors="replace")
        match = re.search(r"\d+(?:\.\d+)+", printed)
        self.version = match[0] if match else None
        self.live[self.name] = self
        # A killed create can still make a guest later. Let it finish, then delete on cancel.
        with anyio.CancelScope(shield=True):
            await self.checked(self.create_argv(), timeout=CREATE_TIMEOUT)
            self._created = True
        await checkpoint_if_cancelled()
        await self.upload(Path(self.config.run_dir) / "workspace")

    async def copy_out(self, workspace: Path) -> None:
        """Replace the host workspace with the final guest workspace. The guest content is untrusted."""
        with tempfile.TemporaryDirectory(prefix="copy-out.", dir=workspace.parent) as directory:
            await self.download(Path(directory))
            final = Path(directory) / "workspace"
            # A link here would make the check engine read a directory outside the trial.
            if final.is_symlink() or not final.is_dir():
                raise GuestError("The final guest workspace is not a directory")
            shutil.rmtree(workspace)
            final.rename(workspace)

    async def denied_requests(self) -> list[DeniedRequest] | None:
        """Save the network evidence and return the denied requests. `None` means unknown."""
        try:
            done = await run_host(self.evidence_argv())
            if done.code == 0:
                (self.evidence_dir / self.evidence_name).write_bytes(done.stdout)
                self._denied = self.parse_denied(done.stdout)
        except (OSError, ValueError, GuestError) as error:
            print(f"Cannot read the network log of {self.name}: {error}", file=sys.stderr)
        return self._denied

    async def destroy(self) -> None:
        """Delete the guest. This runs on each exit path and does not raise."""
        with anyio.CancelScope(shield=True):
            if self._created and self._denied is None:
                await self.denied_requests()
            try:
                deleted = (await run_host(self.delete_argv())).code == 0
                if not deleted:
                    # A failed create can leave no guest to delete.
                    listed = await run_host(self.list_argv())
                    deleted = listed.code == 0 and self.name not in listed.stdout.decode(errors="replace").split()
            except TimeoutError, GuestError:
                deleted = False
            self.live.pop(self.name, None)
            if not deleted:
                self._report_delete_failure()

    def _report_delete_failure(self) -> None:
        print(
            f"Could not delete guest {self.name}. Remove it with: {shlex.join(self.delete_argv())}",
            file=sys.stderr,
            flush=True,
        )

    @classmethod
    def destroy_leftovers(cls) -> None:
        """Delete guests that the sample cleanup did not reach, for example after a second Ctrl-C."""
        for guest in list(cls.live.values()):
            try:
                code = subprocess.run(
                    guest.delete_argv(),
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    timeout=STEP_TIMEOUT,
                    check=False,
                    start_new_session=True,
                ).returncode
            except OSError, subprocess.TimeoutExpired:
                code = -1
            cls.live.pop(guest.name, None)
            if code != 0:
                guest._report_delete_failure()

    @classmethod
    @asynccontextmanager
    async def opened(cls, config: C, evidence_dir: Path) -> AsyncGenerator[Self]:
        """Start a guest that Inspect does not manage, and delete it on each exit path."""
        guest = cls(config)
        guest.evidence_dir = evidence_dir
        try:
            await guest._start()
            yield guest
        finally:
            if guest.name in cls.live:
                await guest.destroy()

    # Inspect's extension contract.

    @override
    @classmethod
    def config_deserialize(cls, config: dict[str, Any]) -> BaseModel:
        return cls.config_type(**config)

    @override
    @classmethod
    async def sample_init(
        cls,
        task_name: str,
        config: SandboxEnvironmentConfigType | None,
        metadata: dict[str, str],
    ) -> dict[str, SandboxEnvironment]:
        if not isinstance(config, cls.config_type):
            raise ValueError(f"{cls.__name__} needs a {cls.config_type.__name__}")
        guest = cls(config)  # ty: ignore[invalid-argument-type]
        try:
            await guest._start()
        except BaseException as error:
            report = on_start_error.get()
            if report is not None and isinstance(error, Exception):
                report(error)
            if guest.name in cls.live:
                await guest.destroy()
            raise
        return {"default": guest}

    @override
    @classmethod
    async def sample_cleanup(
        cls,
        task_name: str,
        config: SandboxEnvironmentConfigType | None,
        environments: dict[str, SandboxEnvironment],
        interrupted: bool,
    ) -> None:
        for environment in environments.values():
            await environment.as_type(cls).destroy()

    @override
    @classmethod
    async def task_cleanup(cls, task_name: str, config: SandboxEnvironmentConfigType | None, cleanup: bool) -> None:
        if cleanup:
            cls.destroy_leftovers()

    @override
    async def exec(
        self,
        cmd: list[str],
        input: str | bytes | None = None,
        cwd: str | None = None,
        env: dict[str, str] | None = None,
        user: str | None = None,
        timeout: int | None = None,
        timeout_retry: bool = True,
        concurrency: bool = True,
    ) -> ExecResult[str]:
        if user is not None:
            raise SandboxUserUnsupportedError(f"The {self.boundary} guest runs commands as its default user only")
        done = await self.command(
            cmd,
            cwd=str(PurePosixPath(GUEST_WORKSPACE) / (cwd or "")),
            env=env,
            stdin=input.encode() if isinstance(input, str) else input,
            timeout=timeout or CREATE_TIMEOUT,
        )
        limit = SandboxEnvironmentLimits.MAX_EXEC_OUTPUT_SIZE
        return ExecResult(
            success=done.code == 0,
            returncode=done.code,
            stdout=done.stdout[-limit:].decode(errors="replace"),
            stderr=done.stderr[-limit:].decode(errors="replace"),
        )

    @override
    async def write_file(self, file: str, contents: str | bytes, *, user: str | None = None) -> None:
        path = str(PurePosixPath(GUEST_WORKSPACE) / file)
        script = 'mkdir -p "$(dirname "$1")" && cat > "$1"'
        result = await self.exec(["sh", "-c", script, "sh", path], input=contents, user=user)
        if not result.success:
            raise PermissionError(f"Cannot write {path}: {result.stderr}")

    @override
    async def read_file(self, file: str, text: bool = True, *, user: str | None = None) -> Any:
        if user is not None:
            raise SandboxUserUnsupportedError(f"The {self.boundary} guest reads files as its default user only")
        path = str(PurePosixPath(GUEST_WORKSPACE) / file)
        if (await self.command(["test", "-d", path], login_shell=False)).code == 0:
            raise IsADirectoryError(path)
        done = await self.command(["cat", path], login_shell=False)
        if done.code:
            raise FileNotFoundError(path)
        if len(done.stdout) > SandboxEnvironmentLimits.MAX_READ_FILE_SIZE:
            raise OutputLimitExceededError(SandboxEnvironmentLimits.MAX_READ_FILE_SIZE_STR, None)
        return done.stdout.decode() if text else done.stdout
