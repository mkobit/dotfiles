"""Cases with more than one user turn. Each fake agent reports what the real one does after a resume."""

import json
import os
import subprocess
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError
from test_claude_runner import RESULT, call
from test_guest import Fake, cli_trial, fake
from test_mocks import MOCKS
from test_run import CASE, command, message, ndjson, record_of, repo, trial

from dotfiles_eval.schema import load_case

__all__ = ["fake", "repo"]

pytestmark = pytest.mark.skipif(os.name != "posix", reason="Requires executable scripts")

TWO_TURNS = CASE.replace(
    'prompt = "Update the workspace."', 'turns = ["Use the name old.", "Correction: use the name new."]'
)


def set_case(repo: Path, text: str) -> None:
    (repo / "evals/group/example/case.toml").write_text(text, encoding="utf-8")
    git = ["git", "-C", str(repo), "-c", "user.name=test", "-c", "user.email=test@example.invalid"]
    subprocess.run([*git, "-c", "commit.gpgsign=false", "commit", "-qam", "turns", "--no-verify"], check=True)


@pytest.fixture
def two_turns(repo: Path) -> Path:
    set_case(repo, TWO_TURNS)
    return repo


def codex(text: str, tokens: int, calls: int, thread: str = "thread-1") -> str:
    commands = [event for number in range(calls) for event in command(10 * number + 1, "true")]
    usage = {"input_tokens": tokens, "output_tokens": tokens}
    started = {"type": "thread.started", "thread_id": thread}
    return ndjson(started, *commands, message(0, text, "final_answer"), {"type": "turn.completed", "usage": usage})


def claude(text: str, tokens: int, calls: int, session: str = "session-1") -> str:
    usage = RESULT["usage"] | {"output_tokens": tokens}
    commands = [event for number in range(calls) for event in call(number, "Bash", {"command": "true"})]
    return ndjson(*commands, RESULT | {"result": text, "session_id": session, "usage": usage})


def assert_two_turns(record: dict[str, Any]) -> None:
    assert (record["turns"], record["tool_calls"], record["tokens"]["output_tokens"]) == (2, 3, 150)
    assert record["final_response"] == "Done."
    turns = [(t["final_response"], t["tool_calls"], t["tokens"]["output_tokens"]) for t in record["turn_records"]]
    assert turns == [("Used old.", 1, 100), ("Done.", 2, 50)]
    assert all(turn["duration_seconds"] > 0 for turn in record["turn_records"])


def test_codex_in_a_guest_resumes_and_reports_each_turn(two_turns: Path, fake: Fake) -> None:
    # A resumed Codex session reports the token total of the session.
    env = {"FAKE_ACTION_2": "new", "FAKE_STREAM_2": codex("Done.", 150, 2)}

    result, run = cli_trial(two_turns, "codex", "sbx", FAKE_ACTION="old", FAKE_STREAM=codex("Used old.", 100, 1), **env)

    assert result.returncode == 0, result.stdout + result.stderr
    assert_two_turns(record_of(run))
    assert (fake.root / "stdin").read_text() == "Use the name old.Correction: use the name new."
    assert fake.guests() == []


def test_claude_resumes_and_reports_each_turn(two_turns: Path, fake: Fake) -> None:
    # A resumed Claude Code session reports the tokens of the turn.
    env = {"FAKE_ACTION_2": "new", "FAKE_STREAM_2": claude("Done.", 50, 2)}

    result, run = cli_trial(
        two_turns, "claude", "openshell", FAKE_ACTION="old", FAKE_STREAM=claude("Used old.", 100, 1), **env
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert_two_turns(record_of(run))
    assert fake.guests() == []


def test_codex_on_the_host_resumes(two_turns: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FAKE_ACTION_2", "new")
    monkeypatch.setenv("FAKE_STREAM_2", codex("Done.", 150, 2))

    result, run = trial(two_turns, "old", stream=codex("Used old.", 100, 1))

    assert result.returncode == 0, result.stdout + result.stderr
    assert_two_turns(record_of(run))


def test_agy_resumes_and_reports_each_turn(two_turns: Path) -> None:
    result, run = trial(two_turns, "{}", "agy")

    assert result.returncode == 0, result.stdout + result.stderr
    record = record_of(run)
    assert record["turns"] == 2
    assert [(t["turns"], t["tokens"]["output_tokens"]) for t in record["turn_records"]] == [(1, 1), (1, 1)]


@pytest.mark.parametrize(
    ("first", "second", "error", "turns"),
    [
        (codex("Used old.", 100, 1), "", "codex.turn-2.jsonl", 2),
        (codex("Used old.", 100, 1), codex("Done.", 150, 2, thread="thread-2"), "did not resume session", 2),
        (codex("Used old.", 100, 1).split("\n", 1)[1], "", "did not report a session", 1),
    ],
    ids=["failed", "new-session", "no-session"],
)
def test_failed_resume_is_a_runner_error(
    two_turns: Path, fake: Fake, first: str, second: str, error: str, turns: int
) -> None:
    env = {"FAKE_ACTION_2": "new", "FAKE_STREAM_2": second}

    result, run = cli_trial(two_turns, "codex", "sbx", FAKE_ACTION="old", FAKE_STREAM=first, **env)

    assert result.returncode == 2, result.stdout + result.stderr
    record = record_of(run)
    assert (record["outcome"], record["checks"], len(record["turn_records"])) == ("runner_error", None, turns)
    assert error in record["error"]
    assert error in record["turn_records"][-1]["error"]
    assert fake.guests() == []


def test_last_turn_without_a_response_does_not_keep_the_earlier_one(two_turns: Path, fake: Fake) -> None:
    second = ndjson({"type": "thread.started", "thread_id": "thread-1"}, {"type": "turn.completed", "usage": None})
    env = {"FAKE_ACTION_2": "new", "FAKE_STREAM_2": second}

    result, run = cli_trial(two_turns, "codex", "sbx", FAKE_ACTION="old", FAKE_STREAM=codex("Done.", 1, 0), **env)

    assert result.returncode == 1, result.stdout + result.stderr
    assert record_of(run)["final_response"] is None


def test_mocked_calls_belong_to_their_turn(repo: Path, fake: Fake) -> None:
    set_case(repo, TWO_TURNS + MOCKS)
    env = {"FAKE_ACTION_2": "new", "FAKE_STREAM_2": codex("Done.", 150, 0)}
    env |= {"FAKE_COMMANDS": json.dumps([["tracker", "list"]]), "FAKE_COMMANDS_2": json.dumps([["tracker", "show"]])}

    result, run = cli_trial(repo, "codex", "sbx", FAKE_ACTION="old", FAKE_STREAM=codex("Used old.", 100, 0), **env)

    assert result.returncode == 0, result.stdout + result.stderr
    record = record_of(run)
    assert [[c["args"] for c in turn["mock_calls"]] for turn in record["turn_records"]] == [[["list"]], [["show"]]]
    assert len(record["mock_calls"]) == 2


@pytest.mark.parametrize(
    "prompts",
    ["", 'prompt = "a"\nturns = ["a", "b"]\n', "turns = []\n", 'turns = ["a"]\n', 'turns = ["a", " "]\n'],
    ids=["none", "both", "empty", "one-turn", "blank-turn"],
)
def test_case_needs_one_valid_prompt_source(prompts: str) -> None:
    body = CASE.replace('prompt = "Update the workspace."\n', prompts)

    with pytest.raises(ValidationError):
        load_case(body.encode())
