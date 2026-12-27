"""A used-up membership limit stops the run. Other runner errors do not."""

import os
from pathlib import Path
from typing import Any

import pytest
from test_claude_runner import RESULT, read_claude
from test_guest import Fake, cli_trial, fake, staged_run
from test_run import TURN, command, ndjson, read_codex, repo
from test_trials import run_trials

from dotfiles_eval.runner import inspect
from dotfiles_eval.runner.limits import UsageLimitError

__all__ = ["fake", "repo"]

# From saved Codex sessions of 2026.
CODEX_LIMIT = (
    "You've hit your usage limit. Upgrade to Pro (https://chatgpt.com/explore/pro), "
    "visit https://chatgpt.com/codex/settings/usage to purchase more credits or try again at {}."
)
# From https://code.claude.com/docs/en/errors#usage-limits
CLAUDE_LIMIT = "You've hit your weekly limit · resets Mon 12:00am"
REJECTED = {"type": "rate_limit_event", "rate_limit_info": {"status": "rejected"}}
NO_CREDITS = {"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "errorCode": "credits_required"}}


def codex_failure(message: str) -> dict[str, object]:
    return {"type": "turn.failed", "error": {"message": message}}


def claude_failure(message: str) -> dict[str, Any]:
    return RESULT | {"is_error": True, "result": message}


@pytest.mark.parametrize(
    ("message", "reset"),
    [
        (CODEX_LIMIT.format("Oct 29th, 2026 12:38 AM"), "Oct 29th, 2026 12:38 AM"),
        ("You\u2019ve hit your usage limit. Try again at 3:35 PM.", "3:35 PM"),
        ("You\u2019ve hit your usage limit. Try again later.", None),
        ("Your workspace is out of credits. Add credits to continue.", None),
    ],
    ids=["other-day", "curly-apostrophe", "no-time", "credits"],
)
def test_codex_limit_and_reset_time(message: str, reset: str | None) -> None:
    with pytest.raises(UsageLimitError, match=r"limit|credits") as caught:
        read_codex(ndjson(codex_failure(message)))

    assert caught.value.reset == reset


@pytest.mark.parametrize(
    ("events", "reset"),
    [
        ([claude_failure(CLAUDE_LIMIT)], "Mon 12:00am"),
        (
            [claude_failure("You've hit your session limit · resets 12:10am (America/Chicago)")],
            "12:10am (America/Chicago)",
        ),
        ([NO_CREDITS, claude_failure("A new message")], None),
        ([claude_failure("Usage credits ran out before the response was finished.")], None),
    ],
    ids=["weekly", "time-zone", "credits-event", "credits-message"],
)
def test_claude_limit_and_reset_time(events: list[dict[str, Any]], reset: str | None) -> None:
    with pytest.raises(UsageLimitError) as caught:
        read_claude(*events)

    assert caught.value.reset == reset


def test_other_failures_are_not_a_limit() -> None:
    _, throttled = read_claude(claude_failure("Server is temporarily limiting requests (not your usage limit)"))
    _, answer = read_codex(ndjson(*command(1, "true", CODEX_LIMIT.format("3:35 PM")), TURN))
    _, overloaded = read_codex(ndjson(codex_failure("Selected model is at capacity.")))
    # Claude Code can continue after a rejection, for example with usage credits.
    _, continued = read_claude(REJECTED, RESULT)

    assert throttled is not None
    assert overloaded is not None
    assert (answer, continued) == (None, None)


def test_limit_stops_new_trials_and_retries_and_keeps_results(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(inspect, "MAX_PARALLEL_TRIALS", 1)

    def act(trial: str, attempt: int) -> str:
        if trial == "1":
            raise RuntimeError("guest failure")
        if trial == "3":
            raise UsageLimitError("No more usage", "3:35 PM")
        return "new"

    code, attempts = run_trials(staged_run(tmp_path), act, trials=5, retries=2)

    assert code == 2
    assert attempts == {"1": 1, "2": 1, "3": 1}
    captured = capsys.readouterr()
    assert "passed: 1 of 1" in captured.out
    assert "runner errors: 2" in captured.out
    assert "3:35 PM" in captured.out
    assert "trials not started: 4 (candidate), 5 (candidate)" in captured.out
    assert "guest failure" in captured.err


def test_cleanup_error_does_not_hide_usage_limit(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(inspect, "MAX_PARALLEL_TRIALS", 1)

    def act(trial: str, attempt: int) -> str:
        try:
            raise UsageLimitError("No more usage", "3:35 PM")
        finally:
            raise RuntimeError("cleanup failure")

    code, attempts = run_trials(staged_run(tmp_path), act, trials=2, retries=2)

    assert code == 2
    assert attempts == {"1": 1}
    output = capsys.readouterr().out
    assert "no more usage" in output
    assert "3:35 PM" in output
    assert "trials not started: 2 (candidate)" in output


@pytest.mark.skipif(os.name != "posix", reason="Requires executable scripts")
@pytest.mark.parametrize(
    ("runner", "guest", "stream", "faults"),
    [
        # The network log of SBX also fails here. It must not hide the limit.
        ("codex", "sbx", ndjson(codex_failure(CODEX_LIMIT.format("3:35 PM"))), "log"),
        ("claude", "openshell", ndjson(claude_failure(CLAUDE_LIMIT)), ""),
    ],
    ids=["codex", "claude"],
)
def test_limit_in_a_guest_has_no_retry_and_removes_the_guest(
    repo: Path, fake: Fake, runner: str, guest: str, stream: str, faults: str
) -> None:
    result, run = cli_trial(
        repo, runner, guest, "--retries", "2", FAKE_STREAM=stream, FAKE_EXIT="1", FAKE_FAULTS=faults
    )

    assert result.exit_code == 2, result.stdout + result.stderr
    assert "no more usage" in result.stdout
    assert sum("create" in call for call in fake.calls()) == 1
    assert fake.guests() == []
    assert (run / "trials/1/workspace/settings.toml").read_text() == 'name = "new"'


@pytest.mark.skipif(os.name != "posix", reason="Requires executable scripts")
def test_failure_after_a_rejected_request_has_a_retry(repo: Path, fake: Fake) -> None:
    failure = claude_failure("API Error: 500 Internal server error")
    # The session continued after the rejection, for example with usage credits.
    result, _ = cli_trial(repo, "claude", "openshell", "--retries", "1", FAKE_STREAM=ndjson(REJECTED, failure))

    assert result.exit_code == 2, result.stdout + result.stderr
    assert "no more usage" not in result.stdout
    assert sum("create" in call for call in fake.calls()) == 2
    assert fake.guests() == []


@pytest.mark.skipif(os.name != "posix", reason="Requires executable scripts")
def test_guest_error_stays_in_the_report_if_the_limit_stops_its_retry(
    repo: Path, fake: Fake, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(inspect, "MAX_PARALLEL_TRIALS", 1)
    options = ("--trials", "2", "--retries", "1")
    stream = ndjson(codex_failure(CODEX_LIMIT.format("3:35 PM")))
    result, _ = cli_trial(repo, "codex", "sbx", *options, FAKE_STREAM=stream, FAKE_FAULTS="create-once")

    assert result.exit_code == 2, result.stdout + result.stderr
    assert "trials not started: none" in result.stdout
    assert "runner errors: 2" in result.stdout
    assert "fake create-once failure" in result.stderr
