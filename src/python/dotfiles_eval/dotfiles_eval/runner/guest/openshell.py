"""OpenShell guest. The caller supplies the gateway, image, provider, and policy."""

import re
import shutil
import tarfile
import tempfile
from pathlib import Path, PurePosixPath
from typing import override

from inspect_ai.util import sandboxenv

from dotfiles_eval.record import DeniedRequest
from dotfiles_eval.runner.guest.base import (
    GUEST_ROOT,
    GuestConfig,
    GuestEnvironment,
    GuestError,
)

# For example `NET:OPEN [MED] DENIED /usr/bin/curl(7) -> example.com:443 [policy:-] [reason:denied]`.
DENIAL = re.compile(r"\b(?:NET|HTTP):\S+ \[\w+\] DENIED (?P<target>[^\[\n]+)(?P<details>.*)")
REASON = re.compile(r"\[reason:([^\]]*)\]")
LOG_LINES = "10000"


class OpenShellConfig(GuestConfig):
    gateway: str
    image: str
    # `None` gives the guest no login.
    provider: str | None
    policy: str
    cpu: str = "2"
    memory: str = "4Gi"


def extract_workspace(archive: Path, directory: Path) -> None:
    """Extract an untrusted tar of the guest workspace. Nothing is written through a link."""
    links: list[tuple[str, Path]] = []
    with tarfile.open(archive) as tar:
        for member in tar:
            name = PurePosixPath(member.name)
            if name.is_absolute() or ".." in name.parts or name.parts[:1] != ("workspace",):
                raise GuestError(f"Unexpected path in the guest workspace: {member.name!r}")
            target = directory / name
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
            elif member.isreg():
                target.parent.mkdir(parents=True, exist_ok=True)
                source = tar.extractfile(member)
                assert source is not None
                with source, target.open("xb") as output:
                    shutil.copyfileobj(source, output)
                target.chmod(member.mode & 0o777)
            elif member.issym():
                links.append((member.linkname, target))
            else:
                raise GuestError(f"The guest workspace has a special file: {member.name!r}")
    # Links come last, so no file is written through one.
    for destination, target in links:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.symlink_to(destination)


@sandboxenv("openshell")
class OpenShellEnvironment(GuestEnvironment[OpenShellConfig]):
    boundary = "openshell"
    config_type = OpenShellConfig
    evidence_name = "openshell.log"

    def _sandbox(self, action: str) -> list[str]:
        return ["openshell", "sandbox", action, "-g", self.config.gateway]

    @override
    def version_argv(self) -> list[str]:
        return ["openshell", "--version"]

    @override
    def create_argv(self) -> list[str]:
        config = self.config
        return [
            *self._sandbox("create"),
            *("--name", self.name, "--from", config.image, "--cpu", config.cpu, "--memory", config.memory),
            *("--no-tty", "--no-auto-providers", "--policy", config.policy),
            *(() if config.provider is None else ("--provider", config.provider)),
            # The main process only keeps the guest up. The trial runs through `exec`.
            *("--detach", "--", "sleep", "infinity"),
        ]

    @override
    def exec_argv(
        self, cmd: list[str], *, cwd: str | None, env: dict[str, str], stdin: bool, login_shell: bool
    ) -> list[str]:
        options = ["--no-tty"]
        options += [] if login_shell else ["--no-login-shell"]
        options += ["--workdir", cwd] if cwd is not None else []
        options += [part for name, value in env.items() for part in ("--env", f"{name}={value}")]
        return [*self._sandbox("exec"), "-n", self.name, *options, "--", *cmd]

    @override
    def delete_argv(self) -> list[str]:
        return [*self._sandbox("delete"), self.name]

    @override
    def list_argv(self) -> list[str]:
        return [*self._sandbox("list"), "--names"]

    @override
    def evidence_argv(self) -> list[str]:
        return ["openshell", "logs", "-g", self.config.gateway, self.name, "-n", LOG_LINES]

    @override
    def parse_denied(self, data: bytes) -> list[DeniedRequest] | None:
        text = data.decode(errors="replace")
        if not text.strip():
            return None
        counts: dict[tuple[str, str | None], int] = {}
        for match in DENIAL.finditer(text):
            # The target is the last word, after an optional process and `->` or an HTTP method.
            host = match["target"].split()[-1]
            reason = REASON.search(match["details"])
            key = (host, reason[1] if reason else None)
            counts[key] = counts.get(key, 0) + 1
        return [DeniedRequest(host=host, reason=reason, count=count) for (host, reason), count in counts.items()]

    @override
    async def upload(self, workspace: Path) -> None:
        await self.checked(
            self.exec_argv(["mkdir", "-p", GUEST_ROOT], cwd=None, env={}, stdin=False, login_shell=False)
        )
        # Without `--no-git-ignore`, the upload drops files that the repository ignores.
        upload = [*self._sandbox("upload"), "--no-git-ignore", self.name, str(workspace), GUEST_ROOT]
        await self.checked(upload)

    @override
    async def download(self, directory: Path) -> None:
        # `sandbox download` permits only paths in `/sandbox`, so stream an archive.
        with tempfile.TemporaryDirectory(prefix="dotfiles-eval-tar.") as scratch:
            archive = Path(scratch) / "workspace.tar"
            tar = ["tar", "-C", GUEST_ROOT, "--hard-dereference", "-cf", "-", "workspace"]
            done = await self.command(tar, stdout=archive, login_shell=False)
            if done.code:
                detail = done.stderr.decode(errors="replace").strip()
                raise GuestError(f"Cannot copy the workspace out of {self.name}: {detail}")
            try:
                extract_workspace(archive, directory)
            except (tarfile.TarError, OSError) as error:
                raise GuestError(f"Cannot read the workspace of {self.name}: {error}") from error
