"""Guest trials with fake `sbx` and `openshell` tools. No test needs a real guest or a model."""

import io
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import tarfile
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import pytest
from inspect_ai.util import SandboxEnvironmentSpec
from test_run import CASE, SKILL, STREAM, record_of, repo, trial
from typer.testing import CliRunner

from dotfiles_eval.main import app
from dotfiles_eval.record import StagedSkill, TrialRecord
from dotfiles_eval.runner import GuestTrial, evaluate_task
from dotfiles_eval.runner.codex import run_codex_in_guest
from dotfiles_eval.runner.guest import GuestEnvironment, GuestError, OpenShellConfig, SbxConfig
from dotfiles_eval.runner.guest.openshell import extract_workspace

__all__ = ["repo"]

pytestmark = pytest.mark.skipif(os.name != "posix", reason="Requires executable scripts")

SECRET = "host-only-value"
# One script acts as `sbx` and `openshell`. A guest is a directory that stands for `/tmp/eval`.
FAKE_TOOL = f"""\
#!{sys.executable}
import io, json, os, shutil, subprocess, sys, time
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

def delete(name):
    fail("delete")
    shutil.rmtree(root / "guests" / name, ignore_errors=True)

def names():
    print("\\n".join(path.name for path in (root / "guests").glob("*")))

def agent(box):
    with (root / "stdin").open("ab") as received:
        received.write(sys.stdin.buffer.read())
    action = os.environ.get("FAKE_ACTION", "new")
    workspace = box / "workspace"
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
    if command[0] in ("mkdir", "chown"):
        return
    if command[1:] == ["--version"]:
        print({{"codex": "codex-cli 1.0.0", "claude": "2.0.0 (Claude Code)"}}[command[0]])
    elif command[0] == "tar":
        if "fifo" in faults:
            os.mkfifo(box / "workspace" / "pipe")
        fail("copy-out")
        raise SystemExit(subprocess.run(["tar", "-C", str(box), *command[3:]]).returncode)
    elif command[0] in ("codex", "claude"):
        fail("exec", 125)
        agent(box)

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


class Fake:
    def __init__(self, root: Path) -> None:
        self.root = root
        bin_dir = root / "bin"
        bin_dir.mkdir(parents=True)
        for name in ("sbx", "openshell"):
            tool = bin_dir / name
            tool.write_text(FAKE_TOOL, encoding="utf-8")
            tool.chmod(0o755)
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


def sbx_trial(repo: Path, **env: str) -> tuple[subprocess.CompletedProcess[str], Path]:
    before = set((repo / ".scratch").glob("skill-eval.*"))
    result = subprocess.run(
        cli("--runner", "codex", "--guest", "sbx", "--case", "group/example"),
        cwd=repo,
        env=os.environ | env,
        capture_output=True,
        text=True,
        check=False,
    )
    (run,) = set((repo / ".scratch").glob("skill-eval.*")) - before
    return result, run


def step(call: list[str]) -> str:
    """Name a fake tool call for the order assertion."""
    words = [word for word in call[1:] if word != "--no-input"]
    if words[0] == "exec":
        command = [word for word in words[1:] if word.startswith(("codex", "mkdir", "chown")) or word == "--version"]
        return " ".join(["exec", *command])
    if words[0] == "cp":
        return "copy in" if ":" in words[-1] else "copy out"
    return words[0]


@pytest.mark.parametrize(("action", "exit_status"), [("new", 0), ("other", 1)])
def test_sbx_trial_runs_each_step_in_a_new_guest(repo: Path, fake: Fake, action: str, exit_status: int) -> None:
    result, run = sbx_trial(repo, FAKE_ACTION=action)

    assert result.returncode == exit_status, result.stdout + result.stderr
    calls = fake.calls()
    assert [step(call) for call in calls] == [
        "version",
        "create",
        "exec mkdir",
        "copy in",
        "exec chown",
        "exec codex --version",
        "exec codex",
        "copy out",
        "policy",
        "rm",
    ]
    create = calls[1]
    name = create[create.index("--name") + 1]
    assert name.startswith("eval-")
    assert len(name) <= 19
    # No path after the agent, so nothing from the host is mounted.
    assert create == ["sbx", "--no-input", "create", "codex", "--name", name, "--skills", "off", "--no-progress"]
    assert "--dangerously-bypass-approvals-and-sandbox" in calls[6]
    assert all(call[1] == "--no-input" for call in calls)
    assert SECRET not in json.dumps(calls)
    assert (fake.root / "stdin").read_bytes() == b"Update the workspace."
    assert not any(word in {"-e", "--env", "--env-file"} for call in calls for word in call)
    assert fake.guests() == []
    assert (run / "workspace/settings.toml").read_text() == f'name = "{action}"'
    record = record_of(run)
    assert (record["boundary"], record["boundary_version"], record["agent_version"]) == ("sbx", "9.9.9", "1.0.0")
    assert record["denied_requests"] == [{"host": "example.com:443", "reason": "default deny", "count": 2}]
    assert (record["tool_calls"], record["skill_read"], record["final_response"]) == (3, True, "Done.")
    provenance = json.loads((run / "provenance.json").read_text())
    assert (provenance["boundary"], provenance["codex_version_actual"]) == ("sbx", "1.0.0")
    assert (run / "sbx-policy-log.json").exists()


@pytest.mark.parametrize(
    ("env", "marker"),
    [({"FAKE_ACTION": "hang"}, "agent-started"), ({"FAKE_FAULTS": "slow-create"}, "creating")],
    ids=["agent", "create"],
)
def test_interrupt_removes_the_guest(repo: Path, fake: Fake, env: dict[str, str], marker: str) -> None:
    process = subprocess.Popen(
        cli("--runner", "codex", "--guest", "sbx", "--case", "group/example"),
        cwd=repo,
        env=os.environ | env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )
    try:
        deadline = time.monotonic() + 30
        while not (fake.root / marker).exists():
            assert process.poll() is None
            assert time.monotonic() < deadline
            time.sleep(0.05)
        # Ctrl-C sends the signal to the whole process group of the terminal.
        os.killpg(process.pid, signal.SIGINT)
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
        ("--runner", "codex", "--guest", "sbx", "--login"),
    ],
)
def test_combination_that_does_not_work_is_rejected(fake: Fake, args: tuple[str, ...]) -> None:
    result = CliRunner().invoke(app, list(args))

    assert result.exit_code == 2
    # Typer adds color codes inside option names on GitHub Actions.
    assert "--guest" in re.sub(r"\x1b\[[0-9;]*m", "", result.output)
    assert not (fake.root / "calls.jsonl").exists()


def test_host_trial_keeps_the_codex_flags(repo: Path) -> None:
    trial(repo, "new")

    argv = json.loads((repo.parent / "bin/codex.argv").read_text())
    assert argv == [
        "-a",
        "never",
        "exec",
        "--json",
        "--ephemeral",
        "--sandbox",
        "workspace-write",
        "--skip-git-repo-check",
        "-c",
        "sandbox_workspace_write.network_access=false",
        "-c",
        'web_search="disabled"',
        "-",
    ]


def staged_run(tmp_path: Path) -> Path:
    run = tmp_path / "run"
    skill = run / "workspace/.agents/skills/example/SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text(SKILL, encoding="utf-8")
    (run / "workspace/settings.toml").write_text('name = "old"\n', encoding="utf-8")
    (run / "case.toml").write_text(CASE, encoding="utf-8")
    (run / "prompt.txt").write_text("Update the workspace.", encoding="utf-8")
    return run


def openshell_spec(run: Path) -> SandboxEnvironmentSpec:
    config = OpenShellConfig(
        run_dir=str(run), gateway="gate", image="image:local", provider="login", policy="/policy.yaml"
    )
    return SandboxEnvironmentSpec("openshell", config)


Execute = Callable[[GuestEnvironment[Any], str, TrialRecord], Awaitable[None]]


def guest_trial(run: Path, spec: SandboxEnvironmentSpec, execute: Execute) -> int:
    return evaluate_task(run, "group/example", "rev", runner_name="test", execute=GuestTrial(spec, execute))


async def claude(guest: GuestEnvironment[Any], prompt: str, record: TrialRecord, *, timeout: int = 30) -> None:
    """Stand for the Claude Code adapter."""
    record.agent_version = await guest.output(["claude", "--version"])
    done = await guest.command(["claude"], stdin=prompt.encode(), timeout=timeout)
    assert done.code == 0
    (Path(guest.config.run_dir) / "response.txt").write_text("Done.", encoding="utf-8")


def test_openshell_trial_uses_the_given_settings(tmp_path: Path, fake: Fake) -> None:
    run = staged_run(tmp_path)

    assert guest_trial(run, openshell_spec(run), claude) == 0

    calls = fake.calls()
    create = next(call for call in calls if call[1:3] == ["sandbox", "create"])
    name = create[create.index("--name") + 1]
    assert create == [
        *("openshell", "sandbox", "create", "-g", "gate", "--name", name, "--from", "image:local"),
        *("--cpu", "2", "--memory", "4Gi", "--no-tty", "--no-auto-providers", "--provider", "login"),
        *("--policy", "/policy.yaml", "--detach", "--", "sleep", "infinity"),
    ]
    assert SECRET not in json.dumps(calls)
    assert not any(word.startswith("--env") for call in calls for word in call)
    assert calls[-1] == ["openshell", "sandbox", "delete", "-g", "gate", name]
    assert calls[-2][:2] == ["openshell", "logs"]
    assert fake.guests() == []
    record = record_of(run)
    assert (record["outcome"], record["boundary"], record["boundary_version"]) == ("pass", "openshell", "8.8.8")
    assert record["denied_requests"] == [
        {"host": "example.com", "reason": "dns", "count": 1},
        {"host": "example.com:443", "reason": "policy_denied", "count": 1},
    ]
    assert (run / "openshell.log").exists()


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
    assert (run / "workspace/settings.toml").exists()


async def broken(guest: GuestEnvironment[Any], prompt: str, record: TrialRecord) -> None:
    raise RuntimeError("adapter defect")


async def slow(guest: GuestEnvironment[Any], prompt: str, record: TrialRecord) -> None:
    await claude(guest, prompt, record, timeout=1)


@pytest.mark.parametrize(("execute", "error"), [(broken, "adapter defect"), (slow, "TimeoutError")])
def test_agent_error_and_timeout_remove_the_guest(
    tmp_path: Path, fake: Fake, monkeypatch: pytest.MonkeyPatch, execute: Execute, error: str
) -> None:
    monkeypatch.setenv("FAKE_ACTION", "hang")
    run = staged_run(tmp_path)

    assert guest_trial(run, openshell_spec(run), execute) == 2

    assert error in record_of(run)["error"]
    assert fake.guests() == []


def codex_trial(run: Path, *, timeout: int = 30) -> int:
    """Run the Codex adapter in a fake SBX guest, as the CLI does."""
    skill = StagedSkill.load(run / "workspace", "example")

    async def codex(guest: GuestEnvironment[Any], prompt: str, record: TrialRecord) -> None:
        await run_codex_in_guest(guest, prompt, run_dir=run, skill=skill, record=record, timeout=timeout)

    return guest_trial(run, SandboxEnvironmentSpec("sbx", SbxConfig(run_dir=str(run), agent="codex")), codex)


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
    assert any("rm" in call for call in fake.calls())
    assert not (run / "workspace").is_symlink()
    if fake.root.joinpath("agent-started").exists():
        record = record_of(run)
        assert (record["outcome"], record["checks"], record["boundary"]) == ("runner_error", None, "sbx")


def test_each_trial_gets_its_own_guest(tmp_path: Path, fake: Fake) -> None:
    codex_trial(staged_run(tmp_path / "first"))
    codex_trial(staged_run(tmp_path / "second"))

    names = [call[call.index("--name") + 1] for call in fake.calls() if "create" in call]
    assert len(set(names)) == 2


def test_unknown_network_log_is_null(tmp_path: Path, fake: Fake, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FAKE_FAULTS", "log")
    run = staged_run(tmp_path)

    assert codex_trial(run) == 0

    assert record_of(run)["denied_requests"] is None
    assert fake.guests() == []


def test_failed_delete_prints_the_command(
    tmp_path: Path, fake: Fake, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("FAKE_FAULTS", "delete")

    assert codex_trial(staged_run(tmp_path)) == 0

    (name,) = fake.guests()
    command = shlex.join(["sbx", "--no-input", "rm", "--force", name])
    assert f"Could not delete guest {name}. Remove it with: {command}" in capfd.readouterr().err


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
