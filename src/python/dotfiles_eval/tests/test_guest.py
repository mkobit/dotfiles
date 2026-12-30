"""Guest trials with a fake `sbx` tool. No test needs a real guest or a model."""

import json
import os
import signal
import subprocess
import sys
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
from dotfiles_eval.runner.guest import GuestEnvironment, SbxConfig
from dotfiles_eval.runner.turn import Turn

__all__ = ["repo"]

pytestmark = pytest.mark.skipif(os.name != "posix", reason="Requires executable scripts")

SECRET = "host-only-value"
# The fake `sbx`. A guest is a directory that stands for `/tmp/eval`.
FAKE_TOOL = f"""\
#!{sys.executable}
import json, os, shutil, subprocess, sys, time
from pathlib import Path

args = sys.argv[1:]
root = Path(os.environ["FAKE_ROOT"])
faults = os.environ.get("FAKE_FAULTS", "").split(",")
with (root / "calls.jsonl").open("a") as calls:
    calls.write(json.dumps(["sbx", *args]) + "\\n")

def fail(step, code=1):
    if step in faults:
        print(f"fake {{step}} failure", file=sys.stderr)
        raise SystemExit(code)

def guest(name):
    path = root / "guests" / name
    if not path.is_dir():
        print("sandbox not found", file=sys.stderr)
        raise SystemExit(125)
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
    elif command[0] in ("codex", "claude"):
        fail("exec", 125)
        agent(box, command)

def local(spec):
    name, path = spec.split(":", 1)
    return guest(name) / path.removeprefix("/tmp/eval").strip("/")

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
elif verb == "policy" and args[0] == "log":
    fail("log")
    blocked = [{{"host": "example.com:443", "reason": "default deny", "count": 2}}]
    print(json.dumps({{"allowed": [], "blocked": blocked}}))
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
        tool = bin_dir / "sbx"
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


def test_sbx_trial_checks_the_guest_result_and_removes_the_guest(repo: Path, fake: Fake) -> None:
    result, run = cli_trial(repo, "codex", "sbx", FAKE_ACTION="other")

    assert result.exit_code == 1, result.stdout + result.stderr
    calls = fake.calls()
    create = next(call for call in calls if "create" in call)
    assert not any("/" in word for word in create), "a path mounts a host directory"
    assert SECRET not in json.dumps(calls)
    assert (fake.root / "stdin").read_bytes() == b"Update the workspace."
    assert fake.guests() == []
    assert (files_of(run) / "workspace/settings.toml").read_text() == 'name = "other"'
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
        (signal.SIGTERM, GUEST_STARTS),
        (signal.SIGHUP, AGENT_RUNS),
    ],
    ids=["interrupt-agent", "terminate-create", "closed-terminal"],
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
    assert (fake.root / "created").exists()
    assert fake.guests() == []
    assert any("rm" in call for call in fake.calls())


@pytest.mark.parametrize(
    "args",
    [
        ("--runner", "agy", "--guest", "sbx"),
        ("--runner", "claude"),
        ("--runner", "claude", "--guest", "sbx", "--effort", "none"),
        ("--runner", "codex", "--guest", "sbx", "--login"),
    ],
)
def test_combination_that_does_not_work_is_rejected(fake: Fake, args: tuple[str, ...]) -> None:
    result = CliRunner().invoke(app, list(args))

    assert result.exit_code == 2
    assert not (fake.root / "calls.jsonl").exists()


def test_host_trial_keeps_the_codex_sandbox(repo: Path) -> None:
    trial(repo, "new")

    argv = json.loads((repo.parent / "bin/codex.argv").read_text())
    assert argv[argv.index("--sandbox") + 1] == "workspace-write"
    assert "--dangerously-bypass-approvals-and-sandbox" not in argv
    overrides = [value for flag, value in pairwise(argv) if flag == "-c"]
    assert "sandbox_workspace_write.network_access=false" in overrides


def test_host_trial_keeps_the_agy_sandbox(repo: Path) -> None:
    result, _ = trial(repo, "{}", "agy")

    assert result.exit_code == 0, result.stdout + result.stderr
    argv = json.loads((repo.parent / "bin/agy.argv").read_text())
    assert "--sandbox" in argv


def staged_run(tmp_path: Path) -> Path:
    run = tmp_path / "run"
    skill = run / "workspace/.agents/skills/example/SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text(SKILL, encoding="utf-8")
    (run / "workspace/settings.toml").write_text('name = "old"\n', encoding="utf-8")
    (run / "case.toml").write_text(CASE, encoding="utf-8")
    return run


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


async def broken(guest: GuestEnvironment[Any], turn: Turn, record: TrialRecord) -> None:
    raise RuntimeError("adapter defect")


def test_adapter_error_removes_the_guest(tmp_path: Path, fake: Fake) -> None:
    run = staged_run(tmp_path)

    assert guest_trial(run, codex_spec(run), broken) == 2

    assert "adapter defect" in record_of(run)["error"]
    assert fake.guests() == []


def codex_spec(run: Path) -> SandboxEnvironmentSpec:
    return SandboxEnvironmentSpec("sbx", SbxConfig(run_dir=str(run), agent="codex"))


def codex_trial(run: Path, *, timeout: int = 30, trials: int = 1) -> int:
    """Run the Codex adapter in a fake SBX guest, as the CLI does."""
    skill = StagedSkill.load(run / "workspace", "example")

    async def codex(guest: GuestEnvironment[Any], turn: Turn, record: TrialRecord) -> None:
        await run_codex_in_guest(guest, turn, skill=skill, record=record, timeout=timeout)

    return guest_trial(run, codex_spec(run), codex, trials)


@pytest.mark.parametrize(
    ("env", "error"),
    [
        ({"FAKE_FAULTS": "create"}, "fake create failure"),
        ({"FAKE_FAULTS": "copy-in"}, "fake copy-in failure"),
        ({"FAKE_FAULTS": "copy-out"}, "fake copy-out failure"),
        ({"FAKE_FAULTS": "exec"}, "exit 125"),
        ({"FAKE_ACTION": "link-workspace"}, "not a directory"),
    ],
    ids=["create", "copy-in", "copy-out", "connection", "linked-workspace"],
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
