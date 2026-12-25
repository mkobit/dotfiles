"""The selected model reaches the agent, and the record names the model that ran."""

import json
import os
from pathlib import Path

import pytest
from test_claude_runner import RESULT
from test_guest import Fake, cli_trial, fake
from test_run import SKILL, ndjson, record_of, repo

from dotfiles_eval.record import StagedSkill, TrialRecord, TurnRecord
from dotfiles_eval.runner import agy, claude_events

__all__ = ["fake", "repo"]

SKILL_FILE = StagedSkill(".agents/skills/example/SKILL.md", frozenset(SKILL.splitlines()))


def agent_words(fake: Fake, agent: str) -> list[str]:
    return next(call for call in fake.calls() if agent in call and "--version" not in call and "create" not in call)


@pytest.mark.skipif(os.name != "posix", reason="Requires executable scripts")
def test_codex_model_comes_from_its_session(
    repo: Path, fake: Fake, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex"))
    session = tmp_path / "codex/sessions/2026/01/02/rollout-2026-01-02T00-00-00-thread-1.jsonl"
    session.parent.mkdir(parents=True)
    contexts = [{"type": "turn_context", "payload": {"model": name}} for name in ("earlier", "ran")]
    session.write_text(ndjson({"type": "session_meta", "payload": {}}, *contexts), encoding="utf-8")

    result, run = cli_trial(repo, "codex", "sbx", "--model", "chosen", "--effort", "high")

    assert result.returncode == 0, result.stdout + result.stderr
    record = record_of(run)
    assert (record["models"], record["selected_model"], record["selected_effort"]) == (["ran"], "chosen", "high")
    words = agent_words(fake, "codex")
    assert "chosen" in words
    assert any("high" in word for word in words)


@pytest.mark.skipif(os.name != "posix", reason="Requires executable scripts")
def test_claude_gets_the_selected_model(repo: Path, fake: Fake) -> None:
    result, _ = cli_trial(
        repo, "claude", "openshell", "--model", "chosen", "--effort", "high", FAKE_STREAM=ndjson(RESULT)
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert {"chosen", "high"} <= set(agent_words(fake, "claude"))


def test_claude_models_are_those_of_the_main_agent() -> None:
    def event(model: str, parent: str | None = None) -> dict[str, object]:
        return {"type": "assistant", "message": {"model": model, "content": []}, "parent_tool_use_id": parent}

    record = TurnRecord()
    events = [event("one"), event("inner", "toolu_1"), event("<synthetic>"), event("two"), event("one"), RESULT]

    claude_events.read_stream(ndjson(*events).encode(), SKILL_FILE, record)

    assert record.models == ["one", "two"]


def test_agy_model_comes_from_its_first_event() -> None:
    init = {"cwd": "/tmp/ws", "tools": [], "permission_mode": "auto", "model": "one"}
    record = TurnRecord()

    agy.fill_record(json.dumps({"event": "init", "conversation_id": "c", "init": init}).encode(), SKILL_FILE, record)

    assert record.models == ["one"]


def test_trial_models_are_unknown_if_one_turn_does_not_report_them() -> None:
    record = TrialRecord()
    record.add_turn(TurnRecord(models=["one"]))
    record.add_turn(TurnRecord(models=["two"]))
    assert record.models == ["one", "two"]

    record.add_turn(TurnRecord())
    assert record.models is None
