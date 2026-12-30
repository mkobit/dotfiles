"""Claude Code trials with a fake `sbx` tool. No test needs a real guest or a model."""

import json
import os
from pathlib import Path
from typing import Any

import pytest
from test_guest import SECRET, Fake, cli_trial, fake
from test_run import SKILL, SKILL_PATH, STAGED, files_of, ndjson, record_of, repo

from dotfiles_eval.record import TurnRecord
from dotfiles_eval.runner import claude_events

__all__ = ["fake", "repo"]

pytestmark = pytest.mark.skipif(os.name != "posix", reason="Requires executable scripts")

USAGE = {
    "input_tokens": 12,
    "cache_creation_input_tokens": 100,
    "cache_read_input_tokens": 1000,
    "output_tokens": 40,
    "output_tokens_details": {"thinking_tokens": 5},
}
RESULT: dict[str, Any] = {
    "type": "result",
    "subtype": "success",
    "is_error": False,
    "num_turns": 7,
    "result": "Done.",
    "usage": USAGE,
}
Event = dict[str, Any]


def call(
    number: int,
    name: str,
    arguments: dict[str, str],
    output: str = "",
    *,
    error: bool = False,
    parent: str | None = None,
) -> list[Event]:
    """A tool call and its result, as Claude Code reports them."""
    use = {"type": "tool_use", "id": f"toolu_{number}", "name": name, "input": arguments}
    result = {"type": "tool_result", "tool_use_id": f"toolu_{number}", "content": output, "is_error": error}
    return [
        {"type": "assistant", "message": {"content": [use]}, "parent_tool_use_id": parent},
        {"type": "user", "message": {"content": [result]}, "parent_tool_use_id": parent},
    ]


SKILL_CALL = call(1, "Skill", {"skill": "example"}, "Launching skill: example")


def read_claude(*events: Event) -> tuple[TurnRecord, str | None]:
    record = TurnRecord()
    return record, claude_events.read_stream(ndjson(*events).encode(), STAGED, record)


def claude_trial(repo: Path, *events: Event, **env: str) -> tuple[int, str, Path]:
    result, run = cli_trial(repo, "claude", "sbx", FAKE_STREAM=ndjson(*events), **env)
    return result.exit_code, result.stdout + result.stderr, run


def test_claude_trial_keeps_the_same_record(repo: Path, fake: Fake) -> None:
    code, output, run = claude_trial(
        repo,
        {"type": "system", "subtype": "init", "skills": ["example"]},
        *SKILL_CALL,
        *call(2, "Bash", {"command": "false"}, "Exit code 1", error=True),
        {"type": "new_event", "message": 3},
        RESULT,
    )

    assert code == 0, output
    assert fake.guests() == []
    assert SECRET not in json.dumps(fake.calls())
    create = next(words for words in fake.calls() if "create" in words)
    kit = create.index("--kit") + 1
    assert Path(create[kit]).name == "agent-claude"
    assert not any("/" in word for word in create[:kit] + create[kit + 1 :]), "a path mounts a host directory"
    assert (files_of(run) / "workspace/settings.toml").read_text() == 'name = "new"'
    record = record_of(run)
    assert (record["boundary"], record["boundary_version"], record["agent_version"]) == ("sbx", "9.9.9", "2.0.0")
    assert (record["turns"], record["tool_calls"], record["failed_calls"]) == (1, 2, 1)
    assert (record["skill_read"], record["final_response"]) == (True, "Done.")
    assert record["tokens"] == {
        "input_tokens": 1112,
        "cached_input_tokens": 1000,
        "cache_write_input_tokens": 100,
        "output_tokens": 40,
        "reasoning_output_tokens": 5,
    }
    provenance = json.loads((run / "provenance.json").read_text())
    assert provenance["claude_version"] == "2.0.0"
    assert provenance["guest"]["kit"]["name"] == "agent-claude"


@pytest.mark.parametrize(
    ("events", "read"),
    [
        (SKILL_CALL, True),
        (call(1, "Read", {"file_path": f"/tmp/eval/workspace/{SKILL_PATH}"}, f"1\t{SKILL}"), True),
        (call(1, "Bash", {"command": "cat /tmp/claude-config/skills/example/SKILL.md"}, SKILL), True),
        (call(1, "Bash", {"command": f"cat {SKILL_PATH}; false"}, f"Exit code 1\n{SKILL}", error=True), True),
        (call(1, "Bash", {"command": f"cat {SKILL_PATH}"}, "Exit code 1\ncat: No such file", error=True), False),
        (call(1, "Skill", {"skill": "other"}, "Launching skill: other"), False),
        (call(1, "Skill", {"skill": "example"}, "Unknown skill", error=True), False),
        (call(1, "Bash", {"command": f"ls {SKILL_PATH}"}, SKILL_PATH), False),
    ],
    ids=[
        "skill-tool",
        "read",
        "profile-path",
        "failed-later",
        "failed-read",
        "other-skill",
        "failed",
        "list-only",
    ],
)
def test_claude_skill_read(events: list[Event], read: bool) -> None:
    record, _ = read_claude(*events, RESULT)

    assert record.skill_read is read


def test_subagent_call_is_a_wrapper() -> None:
    start, end = call(1, "Agent", {"prompt": "Look."}, "Found.")
    inner = call(2, "Bash", {"command": "ls"}, parent="toolu_1")

    record, _ = read_claude(start, *inner, end, RESULT)

    assert record.tool_calls == 1


@pytest.mark.parametrize(
    ("events", "error"),
    [
        ([], "empty"),
        (SKILL_CALL, "no completed turn"),
        ([*SKILL_CALL, RESULT | {"is_error": True, "result": "401 Invalid bearer token"}], "401 Invalid bearer"),
    ],
    ids=["empty", "no-result", "failed-result"],
)
def test_incomplete_claude_stream_is_a_problem(events: list[Event], error: str) -> None:
    _, problem = read_claude(*events)

    assert problem is not None
    assert error in problem


def test_claude_failure_is_a_runner_error(repo: Path, fake: Fake) -> None:
    code, output, run = claude_trial(repo, *SKILL_CALL, RESULT, FAKE_EXIT="3")

    assert code == 2, output
    assert fake.guests() == []
    record = record_of(run)
    assert (record["outcome"], record["checks"]) == ("runner_error", None)
    assert "status 3" in record["error"]
