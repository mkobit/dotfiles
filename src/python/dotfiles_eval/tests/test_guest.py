"""Guest trials with fake `sbx` and `openshell` tools. No test needs a real guest or a model."""

import io
import json
import os
import signal
import subprocess
import sys
import tarfile
import time
from collections.abc import Awaitable, Callable
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest
from inspect_ai.util import SandboxEnvironmentSpec
from test_run import CASE, SKILL, STREAM, files_of, record_of, repo, run_cli, trial
from typer.testing import CliRunner, Result

from dotfiles_eval.main import app
from dotfiles_eval.record import StagedSkill, TrialRecord
from dotfiles_eval.runner import Arm, GuestTrial, evaluate_task
from dotfiles_eval.runner.codex import run_codex_in_guest
from dotfiles_eval.runner.guest import GuestEnvironment, GuestError, OpenShellConfig, SbxConfig
from dotfiles_eval.runner.guest.openshell import extract_workspace
from dotfiles_eval.runner.turn import Turn

__all__ = ["repo"]

pytestmark = pytest.mark.skipif(os.name != "posix", reason="Requires executable scripts")

SECRET = "host-only-value"
# One script acts as `sbx` and `openshell`. A guest is a directory that stands for `/tmp/eval`.
FAKE_TOOL = f"""\
#!{sys.executable}
import json, os, shutil, subprocess, sys, tarfile, time
from pathlib import Path

tool = Path(sys.argv[0]).name
args = sys.argv[1:]
root = Path(os.environ["FAKE_ROOT"])
faults = os.environ.get("FAKE_FAULTS", "").split(",")
with (root / "calls.jsonl").open("a") as calls:
    calls.write(json.dumps([tool, *args]) + "\\n")

def fail(step, code=1):
    if step in faults:
        print(f"fake {{step}} failure", file=sys.stderr)
        raise SystemExit(code)

def guest(name):
    path = root / "guests" / name
    if not path.is_dir():
        print("sandbox not found", file=sys.stderr)
        raise SystemExit(125 if tool == "sbx" else 1)
    return path

def mark(name):
    (root / name).write_text("")

def create(name):
    mark("creating")
    if "slow-create" in faults:
        time.sleep(1.5)
    (root / "guests" / name).mkdir(parents=True)
    fail("create")
    if not (root / "created").exists():
        mark("created")
        fail("create-once")

def delete(name):
    fail("delete")
    shutil.rmtree(root / "guests" / name, ignore_errors=True)

def names():
    print("\\n".join(path.name for path in (root / "guests").glob("*")))

def agent(box, command):
    if "resume" in command or "--resume" in command:
        # The second turn of a case with two turns.
        for name in ("FAKE_ACTION", "FAKE_STREAM", "FAKE_COMMANDS"):
            os.environ[name] = os.environ.get(name + "_2", "[]")
    with (root / "stdin").open("ab") as received:
        received.write(sys.stdin.buffer.read())
    action = os.environ.get("FAKE_ACTION", "new")
    workspace = box / "workspace"
    for line in json.loads(os.environ.get("FAKE_COMMANDS", "[]")):
        subprocess.run(line, stdout=sys.stderr)
    if action == "link-workspace":
        shutil.rmtree(workspace)
        workspace.symlink_to(root)
    else:
        (workspace / "settings.toml").write_text(f'name = "{{action}}"')
    sys.stdout.write(os.environ.get("FAKE_STREAM", ""))
    sys.stdout.flush()
    mark("agent-started")
    if action == "hang":
        time.sleep(30)
    raise SystemExit(int(os.environ.get("FAKE_EXIT", "0")))

def run(name, command):
    box = guest(name)
    # The guest paths are in `/tmp`. Keep them in the directory that stands for the guest.
    paths = {{"/tmp/eval": str(box), "/tmp/claude-config": str(box / "profile")}}
    command = [part.replace("/tmp/eval", paths["/tmp/eval"]).replace("/tmp/claude-config", paths["/tmp/claude-config"])
               for part in command]
    if command[0] == "sh" and "exit-status" in command[2]:
        # A command check.
        if "check-hangs" in faults:
            time.sleep(30)
        if "check-floods" in faults:
            sys.stdout.write("x" * 1000000)
            sys.stdout.flush()
            time.sleep(30)
    if command[0] == "sh" and any(part in ("codex", "claude") for part in command):
        os.environ["PATH"] = command[3] + os.pathsep + os.environ["PATH"]
        fail("exec", 125)
        agent(box, command)
    if command[0] in ("sh", "cat", "chmod"):
        raise SystemExit(subprocess.run(command).returncode)
    if command[0] in ("mkdir", "chown"):
        return
    if command[1:] == ["--version"]:
        print({{"codex": "codex-cli 1.0.0", "claude": "2.0.0 (Claude Code)"}}[command[0]])
    elif command[0] == "tar":
        if "fifo" in faults:
            os.mkfifo(box / "workspace" / "pipe")
        fail("copy-out")
        # The host tar can lack the GNU options that the guest tar has.
        with tarfile.open(fileobj=sys.stdout.buffer, mode="w|") as archive:
            archive.add(box / "workspace", arcname="workspace")
    elif command[0] in ("codex", "claude"):
        fail("exec", 125)
        agent(box, command)

def local(spec):
    name, path = spec.split(":", 1)
    return guest(name) / path.removeprefix("/tmp/eval").strip("/")

if tool == "sbx":
    assert args.pop(0) == "--no-input"
    verb = args.pop(0)
    if verb == "version":
        print("sbx version v9.9.9 abc (build 1)")
    elif verb == "create":
        create(args[args.index("--name") + 1])
    elif verb == "exec":
        while args[0].startswith("-"):
            args = args[1:] if args[0] == "-i" else args[2:]
        run(args[0], args[1:])
    elif verb == "cp":
        source, target = args
        if ":" in target:
            fail("copy-in")
            shutil.copytree(source, local(target) / Path(source).name, symlinks=True)
        else:
            fail("copy-out")
            found = local(source)
            if found.is_symlink():
                os.symlink(os.readlink(found), target)
            else:
                shutil.copytree(found, target, symlinks=True)
    elif verb == "rm":
        delete(args[-1])
    elif verb == "ls":
        names()
    elif verb == "policy":
        fail("log")
        blocked = [{{"host": "example.com:443", "reason": "default deny", "count": 2}}]
        print(json.dumps({{"allowed": [], "blocked": blocked}}))
else:
    if args == ["--version"]:
        print("openshell 8.8.8")
    elif args[0] == "logs":
        print("[1.0] [sandbox] [OCSF ] [ocsf] NET:OPEN [INFO] ALLOWED /usr/bin/claude(3) -> api.example:443")
        print("[2.0] [sandbox] [OCSF ] [ocsf] NET:REFUSE [MED] DENIED example.com [reason:dns]")
        print("[3.0] [sandbox] [OCSF ] [ocsf] NET:OPEN [MED] DENIED /usr/bin/curl(7) -> example.com:443 [policy:-] "
              "[reason:policy_denied]")
    else:
        verb = args[1]
        rest = args[4:]
        if verb == "create":
            create(args[args.index("--name") + 1])
        elif verb == "upload":
            fail("copy-in")
            flag, name, source, target = rest
            assert flag == "--no-git-ignore" and target == "/tmp/eval"
            shutil.copytree(source, guest(name) / Path(source).name, symlinks=True)
        elif verb == "exec":
            split = rest.index("--")
            run(rest[1], rest[split + 1:])
        elif verb == "delete":
            delete(args[-1])
        elif verb == "list":
            names()
"""


FAKE_TIMEOUT = f"""\
#!{sys.executable}
import subprocess, sys
assert sys.argv[1] == "-k"
try:
    code = subprocess.run(sys.argv[4:], timeout=float(sys.argv[3])).returncode
except subprocess.TimeoutExpired:
    code = 124
raise SystemExit(code if code >= 0 else 128 - code)
"""


class Fake:
    def __init__(self, root: Path) -> None:
        self.root = root
        bin_dir = root / "bin"
        bin_dir.mkdir(parents=True)
        for name in ("sbx", "openshell"):
            tool = bin_dir / name
            tool.write_text(FAKE_TOOL, encoding="utf-8")
            tool.chmod(0o755)
        # The guest images have the GNU tool, but macOS does not.
        limit = bin_dir / "timeout"
        limit.write_text(FAKE_TIMEOUT, encoding="utf-8")
        limit.chmod(0o755)
        self.env = {
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "FAKE_ROOT": str(root),
            "FAKE_STREAM": STREAM,
            "HOST_SECRET": SECRET,
        }

    def calls(self) -> list[list[str]]:
        return [json.loads(line) for line in (self.root / "calls.jsonl").read_text().splitlines()]

    def guests(self) -> list[str]:
        return [path.name for path in (self.root / "guests").glob("*")]


@pytest.fixture
def fake(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Fake:
    fake = Fake(tmp_path / "fake")
    for name, value in fake.env.items():
        monkeypatch.setenv(name, value)
    return fake


def cli(*args: str) -> list[str]:
    return [sys.executable, "-c", "from dotfiles_eval.main import entrypoint; entrypoint()", *args]


def cli_trial(repo: Path, runner: str, guest: str, *options: str, **env: str) -> tuple[Result, Path]:
    before = set((repo / ".scratch").glob("skill-eval.*"))
    result = run_cli(repo, "--runner", runner, "--guest", guest, "--case", "group/example", *options, **env)
    (run,) = set((repo / ".scratch").glob("skill-eval.*")) - before
    return result, run


def test_trial_does_not_wait_for_the_input_of_the_terminal(repo: Path, fake: Fake) -> None:
    # Keep the input open, as a terminal does. A trial that reads it does not finish.
    read_end, write_end = os.pipe()
    result = subprocess.run(
        cli("--runner", "codex", "--guest", "sbx", "--case", "group/example"),
        cwd=repo,
        stdin=read_end,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    os.close(read_end)
    os.close(write_end)

    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize(("action", "exit_status"), [("new", 0), ("other", 1)])
def test_sbx_trial_checks_the_guest_result_and_removes_the_guest(
    repo: Path, fake: Fake, action: str, exit_status: int
) -> None:
    result, run = cli_trial(repo, "codex", "sbx", FAKE_ACTION=action)

    assert result.exit_code == exit_status, result.stdout + result.stderr
    calls = fake.calls()
    create = next(call for call in calls if "create" in call)
    assert not any("/" in word for word in create), "a path mounts a host directory"
    assert SECRET not in json.dumps(calls)
    assert (fake.root / "stdin").read_bytes() == b"Update the workspace."
    assert fake.guests() == []
    assert (files_of(run) / "workspace/settings.toml").read_text() == f'name = "{action}"'
    record = record_of(run)
    assert (record["boundary"], record["boundary_version"], record["agent_version"]) == ("sbx", "9.9.9", "1.0.0")
    assert record["denied_requests"] == [{"host": "example.com:443", "reason": "default deny", "count": 2}]
    assert (record["tool_calls"], record["skill_read"], record["final_response"]) == (3, True, "Done.")
    provenance = json.loads((run / "provenance.json").read_text())
    assert (provenance["boundary"], provenance["codex_version_actual"]) == ("sbx", "1.0.0")
    assert (files_of(run) / "sbx-policy-log.json").exists()


AGENT_RUNS = ({"FAKE_ACTION": "hang"}, "agent-started")
GUEST_STARTS = ({"FAKE_FAULTS": "slow-create"}, "creating")


@pytest.mark.parametrize(
    ("number", "state"),
    [
        (signal.SIGINT, AGENT_RUNS),
        (signal.SIGINT, GUEST_STARTS),
        (signal.SIGTERM, AGENT_RUNS),
        (signal.SIGTERM, GUEST_STARTS),
        (signal.SIGHUP, AGENT_RUNS),
    ],
    ids=["interrupt-agent", "interrupt-create", "terminate-agent", "terminate-create", "closed-terminal"],
)
def test_stop_signal_removes_the_guest(
    repo: Path, fake: Fake, number: signal.Signals, state: tuple[dict[str, str], str]
) -> None:
    env, marker = state
    # Only the closed terminal needs a real one. macOS blocks an exit while a terminal has unread output.
    terminal, output = os.openpty() if number == signal.SIGHUP else (None, subprocess.PIPE)
    # A shell starts a background job with SIGINT ignored.
    background = [] if number == signal.SIGINT else ["sh", "-c", 'trap "" INT; exec "$@"', "sh"]
    process = subprocess.Popen(
        [*background, *cli("--runner", "codex", "--guest", "sbx", "--case", "group/example")],
        cwd=repo,
        env=os.environ | env,
        stdout=output,
        stderr=output,
        start_new_session=True,
    )
    if terminal is not None:
        os.close(output)
    try:
        deadline = time.monotonic() + 30
        while not (fake.root / marker).exists():
            assert process.poll() is None
            assert time.monotonic() < deadline
            time.sleep(0.05)
        if number == signal.SIGINT:
            # Ctrl-C sends the signal to the whole process group of the terminal.
            os.killpg(process.pid, number)
        else:
            if terminal is not None:
                os.close(terminal)
            process.send_signal(number)
        process.communicate(timeout=20)
    finally:
        process.kill()

    assert process.returncode != 0
    assert fake.guests() == []
    assert any("rm" in call for call in fake.calls())


@pytest.mark.parametrize(
    "args",
    [
        ("--runner", "agy", "--guest", "sbx"),
        ("--runner", "agy", "--guest", "openshell"),
        ("--runner", "codex", "--guest", "openshell"),
        ("--runner", "claude"),
        ("--runner", "claude", "--guest", "sbx"),
        ("--runner", "claude", "--guest", "openshell", "--effort", "none"),
        ("--runner", "codex", "--guest", "sbx", "--login"),
    ],
)
def test_combination_that_does_not_work_is_rejected(fake: Fake, args: tuple[str, ...]) -> None:
    result = CliRunner().invoke(app, list(args))

    assert result.exit_code == 2
    assert not (fake.root / "calls.jsonl").exists()


def test_codex_is_the_default_runner(repo: Path, fake: Fake) -> None:
    result = run_cli(repo, "--guest", "sbx", "--case", "group/example")

    assert result.exit_code == 0, result.stdout + result.stderr
    (run,) = (repo / ".scratch").iterdir()
    assert json.loads((run / "provenance.json").read_text())["runner"] == "codex"


def test_host_trial_keeps_the_codex_sandbox(repo: Path) -> None:
    trial(repo, "new")

    argv = json.loads((repo.parent / "bin/codex.argv").read_text())
    assert argv[argv.index("--sandbox") + 1] == "workspace-write"
    assert "--dangerously-bypass-approvals-and-sandbox" not in argv


def staged_run(tmp_path: Path) -> Path:
    run = tmp_path / "run"
    skill = run / "workspace/.agents/skills/example/SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text(SKILL, encoding="utf-8")
    (run / "workspace/settings.toml").write_text('name = "old"\n', encoding="utf-8")
    (run / "case.toml").write_text(CASE, encoding="utf-8")
    return run


def openshell_spec(run: Path) -> SandboxEnvironmentSpec:
    config = OpenShellConfig(
        run_dir=str(run), gateway="gate", image="image:local", provider="login", policy="/policy.yaml"
    )
    return SandboxEnvironmentSpec("openshell", config)


Execute = Callable[[GuestEnvironment[Any], Turn, TrialRecord], Awaitable[None]]


def guest_trial(run: Path, spec: SandboxEnvironmentSpec, execute: Execute, trials: int = 1) -> int:
    return evaluate_task(
        run,
        "group/example",
        "rev",
        [Arm("candidate", run, GuestTrial(spec, execute))],
        runner_name="test",
        trials=trials,
    )


async def claude(guest: GuestEnvironment[Any], turn: Turn, record: TrialRecord, *, timeout: int = 30) -> None:
    """Stand for the Claude Code adapter."""
    record.agent_version = await guest.output(["claude", "--version"])
    done = await guest.command(["claude"], stdin=turn.prompt.encode(), timeout=timeout)
    assert done.code == 0
    (turn.trial_dir / "response.txt").write_text("Done.", encoding="utf-8")


def test_openshell_trial_uses_the_given_settings(tmp_path: Path, fake: Fake) -> None:
    run = staged_run(tmp_path)

    assert guest_trial(run, openshell_spec(run), claude) == 0

    calls = fake.calls()
    create = next(call for call in calls if call[1:3] == ["sandbox", "create"])
    options = dict(pairwise(create))
    assert (options["-g"], options["--from"]) == ("gate", "image:local")
    assert (options["--provider"], options["--policy"]) == ("login", "/policy.yaml")
    assert "--no-auto-providers" in create
    assert len(options["--name"]) <= 19, "OpenShell rejects a longer name"
    assert SECRET not in json.dumps(calls)
    assert fake.guests() == []
    record = record_of(run)
    assert (record["outcome"], record["boundary"], record["boundary_version"]) == ("pass", "openshell", "8.8.8")
    assert record["denied_requests"] == [
        {"host": "example.com", "reason": "dns", "count": 1},
        {"host": "example.com:443", "reason": "policy_denied", "count": 1},
    ]
    assert (files_of(run) / "openshell.log").exists()


@pytest.mark.parametrize(
    ("faults", "error"),
    [
        ("create", "fake create failure"),
        ("copy-in", "fake copy-in failure"),
        ("copy-out", "fake copy-out failure"),
        ("fifo", "special file"),
    ],
)
def test_openshell_failure_removes_the_guest(
    tmp_path: Path,
    fake: Fake,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    faults: str,
    error: str,
) -> None:
    monkeypatch.setenv("FAKE_FAULTS", faults)
    run = staged_run(tmp_path)

    assert guest_trial(run, openshell_spec(run), claude) == 2

    assert error in capfd.readouterr().err
    assert fake.guests() == []
    assert all((trial / "workspace/settings.toml").exists() for trial in run.glob("trials/*"))


async def broken(guest: GuestEnvironment[Any], turn: Turn, record: TrialRecord) -> None:
    raise RuntimeError("adapter defect")


async def slow(guest: GuestEnvironment[Any], turn: Turn, record: TrialRecord) -> None:
    await claude(guest, turn, record, timeout=1)


@pytest.mark.parametrize(("execute", "error"), [(broken, "adapter defect"), (slow, "TimeoutError")])
def test_agent_error_and_timeout_remove_the_guest(
    tmp_path: Path, fake: Fake, monkeypatch: pytest.MonkeyPatch, execute: Execute, error: str
) -> None:
    monkeypatch.setenv("FAKE_ACTION", "hang")
    run = staged_run(tmp_path)

    assert guest_trial(run, openshell_spec(run), execute) == 2

    assert error in record_of(run)["error"]
    assert fake.guests() == []


def codex_trial(run: Path, *, timeout: int = 30, trials: int = 1) -> int:
    """Run the Codex adapter in a fake SBX guest, as the CLI does."""
    skill = StagedSkill.load(run / "workspace", "example")

    async def codex(guest: GuestEnvironment[Any], turn: Turn, record: TrialRecord) -> None:
        await run_codex_in_guest(guest, turn, skill=skill, record=record, timeout=timeout)

    return guest_trial(run, SandboxEnvironmentSpec("sbx", SbxConfig(run_dir=str(run), agent="codex")), codex, trials)


@pytest.mark.parametrize(
    ("env", "error"),
    [
        ({"FAKE_FAULTS": "create"}, "fake create failure"),
        ({"FAKE_FAULTS": "copy-in"}, "fake copy-in failure"),
        ({"FAKE_FAULTS": "copy-out"}, "fake copy-out failure"),
        ({"FAKE_FAULTS": "exec"}, "exit 125"),
        ({"FAKE_EXIT": "3"}, "codex exec exited with status 3"),
        ({"FAKE_STREAM": ""}, "codex.jsonl is empty"),
        ({"FAKE_ACTION": "link-workspace"}, "not a directory"),
    ],
    ids=["create", "copy-in", "copy-out", "connection", "agent", "stream", "linked-workspace"],
)
def test_guest_failure_is_a_runner_error_and_removes_the_guest(
    tmp_path: Path,
    fake: Fake,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    env: dict[str, str],
    error: str,
) -> None:
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    run = staged_run(tmp_path)

    assert codex_trial(run) == 2

    stderr = capfd.readouterr().err
    assert error in stderr
    assert "Could not delete guest" not in stderr
    assert fake.guests() == []
    assert not any((trial / "workspace").is_symlink() for trial in run.glob("trials/*"))
    if fake.root.joinpath("agent-started").exists():
        record = record_of(run)
        assert (record["outcome"], record["checks"], record["boundary"]) == ("runner_error", None, "sbx")


def test_unknown_network_log_is_null(tmp_path: Path, fake: Fake, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FAKE_FAULTS", "log")
    run = staged_run(tmp_path)

    assert codex_trial(run) == 0

    assert record_of(run)["denied_requests"] is None
    assert fake.guests() == []


def test_failed_delete_names_the_guest(
    tmp_path: Path, fake: Fake, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("FAKE_FAULTS", "delete")

    assert codex_trial(staged_run(tmp_path)) == 0

    (name,) = fake.guests()
    assert name in capfd.readouterr().err


def test_codex_timeout_in_a_guest_keeps_the_partial_record(
    tmp_path: Path, fake: Fake, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_ACTION", "hang")
    run = staged_run(tmp_path)

    assert codex_trial(run, timeout=1) == 2

    record = record_of(run)
    assert "codex exec did not finish in 1 seconds" in record["error"]
    assert (record["tool_calls"], record["final_response"]) == (3, "Done.")
    assert fake.guests() == []


@pytest.mark.parametrize(
    "members",
    [
        [("workspace/../escape", None)],
        [("/workspace/escape", None)],
        [("elsewhere", None)],
        [("workspace/link", "/tmp"), ("workspace/link/escape", None)],
    ],
    ids=["parent", "absolute", "other-root", "through-a-link"],
)
def test_archive_from_a_guest_cannot_write_outside(tmp_path: Path, members: list[tuple[str, str | None]]) -> None:
    archive = tmp_path / "workspace.tar"
    with tarfile.open(archive, "w") as tar:
        for name, link in members:
            info = tarfile.TarInfo(name)
            if link is None:
                tar.addfile(info, io.BytesIO())
            else:
                info.type, info.linkname = tarfile.SYMTYPE, link
                tar.addfile(info)

    with pytest.raises((GuestError, OSError)):
        extract_workspace(archive, tmp_path / "out")

    assert not (tmp_path / "escape").exists()
    assert not Path("/tmp/escape").exists()


def test_archive_keeps_links_and_execute_permission(tmp_path: Path) -> None:
    source = tmp_path / "source/workspace"
    source.mkdir(parents=True)
    (source / "run.sh").write_text("#!/bin/sh\n")
    (source / "run.sh").chmod(0o755)
    (source / "link").symlink_to("/etc/passwd")
    archive = tmp_path / "workspace.tar"
    with tarfile.open(archive, "w") as tar:
        tar.add(source, arcname="workspace")

    extract_workspace(archive, tmp_path / "out")

    assert os.access(tmp_path / "out/workspace/run.sh", os.X_OK)
    assert os.readlink(tmp_path / "out/workspace/link") == "/etc/passwd"
