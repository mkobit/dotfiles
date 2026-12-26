"""Commands on the files of an agent run only in a guest that has no login and no network."""

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest
import yaml
from test_arms import git
from test_claude_runner import RESULT
from test_guest import Fake, cli, cli_trial, fake
from test_run import CASE, files_of, ndjson, record_of, repo, trial

from dotfiles_eval import checks
from dotfiles_eval.runner.guest import commands
from dotfiles_eval.schema import load_case

__all__ = ["fake", "repo"]

posix = pytest.mark.skipif(os.name != "posix", reason="Requires executable scripts")
REPO = Path(__file__).parents[4]


def guest_check(script: str, pattern: str = "^ok$") -> str:
    run = json.dumps(["sh", "-c", script])
    return f"\n[[checks]]\ntype = \"guest-command\"\nrun = {run}\npattern = '{pattern}'\n"


def with_checks(repo: Path, *extra: str) -> Path:
    (repo / "evals/group/example/case.toml").write_text(CASE + "".join(extra), encoding="utf-8")
    git(repo, "commit", "-qam", "commands", "--no-verify")
    return repo


def last_check(run: Path) -> dict[str, Any]:
    return record_of(run)["checks"][-1]


@posix
@pytest.mark.parametrize(
    ("script", "passed"),
    [
        ("grep -q new settings.toml && echo ok", True),
        ("echo wrong", False),
        ("echo ok; exit 3", False),
        ("echo ok >&2", False),
        ("echo ok; kill -9 $PPID", False),
    ],
    ids=["right", "wrong-output", "failed-with-the-output", "only-stderr", "kills-its-limit"],
)
def test_command_result_decides_the_check(repo: Path, fake: Fake, script: str, passed: bool) -> None:
    result, run = cli_trial(with_checks(repo, guest_check(script)), "codex", "sbx")

    assert result.exit_code == (0 if passed else 1), result.stdout + result.stderr
    assert last_check(run)["passed"] is passed
    assert fake.guests() == []


@posix
def test_command_guest_has_no_login_and_no_network(repo: Path, fake: Fake) -> None:
    _, run = cli_trial(with_checks(repo, guest_check("echo ok")), "claude", "openshell", FAKE_STREAM=ndjson(RESULT))

    creates = [words for words in fake.calls() if words[:3] == ["openshell", "sandbox", "create"]]
    (check_guest,) = [words for words in creates if "--provider" not in words]
    assert len(creates) == 2, "the command must not run in the guest that has the login"
    assert "--no-auto-providers" in check_guest
    assert check_guest[check_guest.index("--policy") + 1].endswith("policies/evals/check-command.yaml")
    name = check_guest[check_guest.index("--name") + 1]
    runs = [words for words in fake.calls() if any("echo ok" in word for word in words)]
    assert runs
    assert all(words[:3] == ["openshell", "sandbox", "exec"] and name in words for words in runs)
    assert json.loads((run / "provenance.json").read_text())["command_guest"]["provider"] is None


def test_policy_of_the_command_guest_has_no_network_rule() -> None:
    policy = yaml.safe_load((REPO / "src/openshell/policies/evals/check-command.yaml").read_text(encoding="utf-8"))

    assert policy["network_policies"] == {}


@posix
def test_command_runs_only_through_the_guest_tool(repo: Path, fake: Fake, monkeypatch: pytest.MonkeyPatch) -> None:
    started: list[list[str]] = []
    start = subprocess.Popen.__init__

    def recorded(process: subprocess.Popen[Any], args: Any, *rest: Any, **options: Any) -> None:
        started.append([args] if isinstance(args, str) else [str(part) for part in args])
        start(process, args, *rest, **options)

    monkeypatch.setattr(subprocess.Popen, "__init__", recorded)

    cli_trial(with_checks(repo, guest_check("echo ok")), "codex", "sbx")

    assert {words[0] for words in started if any("echo ok" in word for word in words)} == {"openshell"}


@posix
@pytest.mark.parametrize(
    ("run", "faults"),
    [('["no-such-tool"]', ""), ('["true"]', "check-hangs"), ('["true"]', "check-floods")],
    ids=["no-tool", "guest-hangs", "too-much-output"],
)
def test_guest_that_cannot_run_the_command_is_a_runner_error(
    repo: Path, fake: Fake, monkeypatch: pytest.MonkeyPatch, run: str, faults: str
) -> None:
    monkeypatch.setattr(commands, "TIMEOUT", 1)
    monkeypatch.setattr(commands, "GUEST_MARGIN", 1)
    check = f"\n[[checks]]\ntype = \"guest-command\"\nrun = {run}\npattern = 'x'\n"

    result, files = cli_trial(with_checks(repo, check), "codex", "sbx", FAKE_FAULTS=faults)

    assert result.exit_code == 2, result.stdout + result.stderr
    assert (record_of(files)["outcome"], record_of(files)["checks"]) == ("runner_error", None)
    assert fake.guests() == []


@posix
def test_command_that_does_not_finish_fails_the_check(repo: Path, fake: Fake, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(commands, "TIMEOUT", 1)

    slow = guest_check("echo changed > settings.toml; sleep 5; echo ok")
    after = guest_check("grep -q new settings.toml && echo changed > settings.toml && echo ok")
    result, run = cli_trial(with_checks(repo, slow, after), "codex", "sbx")

    assert result.exit_code == 1, result.stdout + result.stderr
    stopped, later = record_of(run)["checks"][-2:]
    assert "time limit" in stopped["reason"]
    assert later["passed"], "a stopped command must not have an effect on the next one"
    assert (files_of(run) / "workspace/settings.toml").read_text() == 'name = "new"'
    assert len(list((files_of(run) / commands.DIRECTORY).rglob("openshell.log"))) == 2, "each guest keeps its log"
    assert fake.guests() == []


# An agent with one child in its process group and one in a session of its own.
AGENT_WITH_CHILDREN = f"""\
#!{sys.executable}
import os, subprocess, sys, time
from pathlib import Path

if sys.argv[1] == "--version":
    print("codex-cli 1.0.0")
    raise SystemExit
children = [subprocess.Popen(["sleep", "30"], start_new_session=own) for own in (False, True)]
started = Path(os.environ["FAKE_ROOT"], "started")
started.with_suffix(".part").write_text(" ".join(str(pid) for pid in (os.getpid(), *(child.pid for child in children))))
started.with_suffix(".part").rename(started)
time.sleep(30)
"""


def is_running(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def assert_no_process_stays(pids: list[int]) -> None:
    # The system can need a moment to remove a killed process.
    deadline = time.monotonic() + 5
    while any(is_running(pid) for pid in pids) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert [pid for pid in pids if is_running(pid)] == []


# The stop flag and the signals apply to the whole process, so use a new one for each test.
RUN_AGENT = """
import os, signal, sys
from pathlib import Path
from dotfiles_eval.runner.host import run_agent, stop_agents

# A background job can start with SIGINT ignored.
signal.signal(signal.SIGINT, signal.default_int_handler)
if sys.argv[1] == "stopped":
    stop_agents()
with open(os.devnull, "wb") as null:
    run_agent(sys.argv[3:], cwd=Path(sys.argv[2]), env=dict(os.environ), stdout=null, stderr=null, timeout=2)
"""


def run_agent_process(state: str, cwd: Path, *command: str, path: str = os.environ["PATH"]) -> None:
    argv = [sys.executable, "-c", RUN_AGENT, state, str(cwd), *command]
    done = subprocess.run(argv, env=os.environ | {"PATH": path}, capture_output=True, check=False, timeout=20)
    assert done.returncode != 0


@posix
def test_agent_does_not_start_after_a_stop(tmp_path: Path) -> None:
    run_agent_process("stopped", tmp_path, "touch", "started")

    assert not (tmp_path / "started").exists()


@posix
def test_timeout_kills_the_agent_and_its_children(tmp_path: Path) -> None:
    # The parent of the first `sleep` ends, so only its process group connects it to the agent.
    orphan = "(sleep 30 & echo $! >>pids)"
    own_session = f'{sys.executable} -c \'import os; os.setsid(); os.execvp("sleep", ["sleep", "30"])\' &'

    run_agent_process("runs", tmp_path, "sh", "-c", f"echo $$ >pids; {orphan}; {own_session} echo $! >>pids; wait")

    pids = [int(pid) for pid in (tmp_path / "pids").read_text().split()]
    assert len(pids) == 3
    assert_no_process_stays(pids)


@posix
def test_second_interrupt_does_not_keep_the_agent(tmp_path: Path) -> None:
    ps = tmp_path / "bin/ps"
    ps.parent.mkdir()
    ps.write_text("#!/bin/sh\nkill -INT $PPID\nexec sleep 1\n")
    ps.chmod(0o755)

    path = f"{ps.parent}{os.pathsep}{os.environ['PATH']}"
    run_agent_process("runs", tmp_path, "sh", "-c", "echo $$ >pids; exec sleep 30", path=path)

    assert_no_process_stays([int((tmp_path / "pids").read_text())])


@posix
@pytest.mark.parametrize(("number", "state"), [(signal.SIGTERM, "agent"), (signal.SIGHUP, "check")])
def test_stop_signal_ends_a_host_run_and_removes_the_check_guest(
    repo: Path, fake: Fake, tmp_path: Path, number: signal.Signals, state: str
) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    hang = 'echo $$ >"$FAKE_ROOT/started"; exec sleep 30'
    codex = bin_dir / "codex"
    finishes = '#!/bin/sh\n[ "$1" = --version ] && { echo "codex-cli 1.0.0"; exit; }\nprintf %s "$FAKE_STREAM"\n'
    codex.write_text(AGENT_WITH_CHILDREN if state == "agent" else finishes)
    codex.chmod(0o755)
    process = subprocess.Popen(
        cli("--case", "group/example"),
        cwd=with_checks(repo, guest_check(hang)),
        env=os.environ | {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"},
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )
    try:
        deadline = time.monotonic() + 30
        while not (fake.root / "started").exists() or not (fake.root / "started").read_text().strip():
            assert process.poll() is None
            assert time.monotonic() < deadline
            time.sleep(0.05)
        assert len(fake.guests()) == (0 if state == "agent" else 1)
        process.send_signal(number)
        process.communicate(timeout=20)
    finally:
        process.kill()

    assert process.returncode != 0
    assert fake.guests() == []
    if state == "agent":
        assert_no_process_stays([int(pid) for pid in (fake.root / "started").read_text().split()])


@posix
def test_run_stops_before_the_agent_if_openshell_is_not_ready(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    broken = tmp_path / "broken/openshell"
    broken.parent.mkdir()
    broken.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    broken.chmod(0o755)
    monkeypatch.setenv("PATH", f"{broken.parent}{os.pathsep}{os.environ['PATH']}")

    result, run = trial(with_checks(repo, guest_check("echo ok")), "new")

    assert result.exit_code != 0
    assert "OpenShell is not ready" in str(result.exception)
    assert not (run / "trials").exists()


@pytest.mark.parametrize("extra", ["turn = 1\n", 'file = "a"\n'])
def test_check_with_a_field_it_does_not_support_is_rejected(tmp_path: Path, extra: str) -> None:
    text = CASE + guest_check("echo ok") + extra
    manifest = tmp_path / "case.toml"
    manifest.write_text(text, encoding="utf-8")

    with pytest.raises(ValueError):
        load_case(text.encode())
    with pytest.raises(checks.InvalidCheckRunError):
        checks.run_checks(manifest, tmp_path)


@pytest.mark.parametrize("results", [None, "", '{"run": ["other"], "exit_code": 0, "stdout": "ok"}\n', "[]\n"])
def test_engine_does_not_decide_without_the_guest_result(tmp_path: Path, results: str | None) -> None:
    manifest = tmp_path / "case.toml"
    manifest.write_text(CASE + guest_check("echo ok"), encoding="utf-8")
    path = None
    if results is not None:
        path = tmp_path / "results.jsonl"
        path.write_text(results, encoding="utf-8")

    with pytest.raises(checks.InvalidCheckRunError):
        checks.run_checks(manifest, tmp_path, guest_commands=path)
