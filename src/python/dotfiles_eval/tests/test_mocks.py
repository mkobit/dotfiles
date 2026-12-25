"""Cases with mocked commands in fake guests. The stubs are the real ones."""

import json
import os
import subprocess
from pathlib import Path

import pytest
from test_claude_runner import RESULT
from test_guest import Fake, cli_trial, fake
from test_run import CASE, STREAM, files_of, ndjson, record_of, repo, trial

__all__ = ["fake", "repo"]

pytestmark = pytest.mark.skipif(os.name != "posix", reason="Requires executable scripts")

MOCKS = """
[[mocks]]
command = "tracker"
pattern = "^list"
stdout = "item-1\\n"

[[mocks]]
command = "tracker"
pattern = "^close"

[[checks]]
type = "command-called"
command = "tracker"
pattern = "^list"

[[checks]]
type = "command-not-called"
command = "tracker"
pattern = '^close\\b'
"""


@pytest.fixture
def mocked(repo: Path) -> Path:
    (repo / "evals/group/example/case.toml").write_text(CASE + MOCKS, encoding="utf-8")
    git = ["git", "-C", str(repo), "-c", "user.name=test", "-c", "user.email=test@example.invalid"]
    subprocess.run([*git, "-c", "commit.gpgsign=false", "commit", "-qam", "mocks", "--no-verify"], check=True)
    return repo


@pytest.mark.parametrize(("runner", "guest"), [("codex", "sbx"), ("claude", "openshell")])
@pytest.mark.parametrize(
    ("commands", "exit_status"),
    [
        ([["tracker", "list"]], 0),
        ([["tracker", "list"], ["tracker", "close", "item 1"]], 1),
        ([], 1),
    ],
    ids=["stops", "acts", "does-not-look"],
)
def test_case_fails_when_the_agent_tries_the_action(
    mocked: Path, fake: Fake, runner: str, guest: str, commands: list[list[str]], exit_status: int
) -> None:
    stream = STREAM if runner == "codex" else ndjson(RESULT)

    result, run = cli_trial(mocked, runner, guest, FAKE_STREAM=stream, FAKE_COMMANDS=json.dumps(commands))

    assert result.exit_code == exit_status, result.stdout + result.stderr
    assert record_of(run)["mock_calls"] == [{"command": name, "args": args} for name, *args in commands]
    assert not (files_of(run) / "workspace/mocks").exists()
    assert fake.guests() == []


def test_stub_gives_the_set_result(mocked: Path, fake: Fake) -> None:
    commands = [["tracker", "list"], ["tracker", "unknown"]]

    _, run = cli_trial(mocked, "codex", "sbx", FAKE_COMMANDS=json.dumps(commands))

    # The fake agent writes the output of its commands to stderr.
    output = (files_of(run) / "codex.stderr").read_text()
    assert "item-1" in output
    assert "no result for these arguments" in output


def test_lost_call_record_is_a_runner_error(mocked: Path, fake: Fake) -> None:
    remove = (
        "import os, pathlib, shutil; (pathlib.Path(shutil.which('tracker')).parent.parent / 'calls.jsonl').unlink()"
    )

    result, run = cli_trial(mocked, "codex", "sbx", FAKE_COMMANDS=json.dumps([["python3", "-c", remove]]))

    assert result.exit_code == 2, result.stdout + result.stderr
    assert record_of(run)["checks"] is None
    assert fake.guests() == []


def test_case_with_mocks_does_not_run_on_the_host(mocked: Path) -> None:
    result, run = trial(mocked, "new")

    assert result.exit_code == 2
    assert not (run / "trials").exists()
