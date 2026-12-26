"""Read the NDJSON events of `codex exec --json` into a trial record.

Codex changes often. Unknown event types, unknown item types, and extra fields are ignored.
"""

import json
from typing import Any

from pydantic import BaseModel, ConfigDict

from dotfiles_eval.record import StagedSkill, Tokens, TurnRecord
from dotfiles_eval.runner.limits import raise_codex_limit

# Item types that are one action. A `tool_call` item can be a wrapper around these.
ACTIONS = frozenset({"command_execution", "file_change", "mcp_tool_call", "web_search", "collab_tool_call"})
WRAPPER = "tool_call"
MESSAGE = "agent_message"


class EventModel(BaseModel):
    model_config = ConfigDict(strict=True, extra="ignore", frozen=True)


class Item(EventModel):
    type: str
    id: str
    status: str | None = None
    command: str = ""
    aggregated_output: str = ""
    exit_code: int | None = None
    text: str = ""
    phase: str | None = None

    @property
    def failed(self) -> bool:
        return self.status in {"failed", "declined"} or self.exit_code not in (None, 0)


class Failure(EventModel):
    message: str


def read_stream(data: bytes, skill: StagedSkill, record: TurnRecord) -> str | None:
    """Fill the record from the stream. Return why the stream is not a complete trial, if it is not.

    Raise `UsageLimitError` after that if the account has no more usage.
    """
    problems: list[str] = []
    failures: list[str] = []
    events = 0
    turns = 0
    usage: list[Tokens] = []
    calls: dict[str, Item] = {}
    open_wrappers: set[str] = set()
    used_wrappers: set[str] = set()
    messages: dict[str, Item] = {}
    for number, line in enumerate(data.split(b"\n"), 1):
        if not line.strip():
            continue
        try:
            event = json.loads(line)
            kind = event["type"]
        except ValueError, KeyError, TypeError:
            problems.append(f"Line {number} of codex.jsonl is not a JSON event")
            continue
        events += 1
        try:
            record.session_id = _thread_id(event) or record.session_id
            if kind == "turn.completed":
                turns += 1
                if event.get("usage") is not None:
                    usage.append(Tokens.model_validate(_known(event["usage"])))
            elif kind == "turn.failed":
                failures.append(Failure.model_validate(event.get("error")).message)
                problems.append(f"Codex turn failed: {failures[-1]}")
            elif kind in {"item.started", "item.updated", "item.completed"}:
                raw = event.get("item")
                item_type = raw.get("type") if isinstance(raw, dict) else None
                if item_type not in ACTIONS | {WRAPPER, MESSAGE}:
                    continue
                item = Item.model_validate(raw)
                if item_type == MESSAGE:
                    messages[item.id] = item
                    continue
                calls[item.id] = item
                if item_type in ACTIONS:
                    used_wrappers |= open_wrappers
                elif kind == "item.completed":
                    open_wrappers.discard(item.id)
                else:
                    open_wrappers.add(item.id)
        except ValueError:
            problems.append(f"Line {number} of codex.jsonl has an unexpected {kind} shape")
    if not events:
        return ". ".join(problems) or "codex.jsonl is empty"
    if not turns and not problems:
        problems.append("codex.jsonl has no completed turn")
    actions = [item for key, item in calls.items() if key not in used_wrappers]
    record.turns = turns
    record.tool_calls = len(actions)
    record.failed_calls = sum(item.failed for item in actions)
    record.tokens = Tokens.total(usage)
    commands = [item for item in actions if item.type == "command_execution"]
    record.add_skill_reads(
        skill, lambda staged: any(staged.shown_by(item.command, item.aggregated_output) for item in commands)
    )
    record.final_response = _final_response(list(messages.values()), completed=turns > 0)
    raise_codex_limit(failures)
    return ". ".join(problems) or None


def _thread_id(event: dict[str, Any]) -> str | None:
    thread_id = event.get("thread_id") if event["type"] == "thread.started" else None
    return thread_id if isinstance(thread_id, str) else None


def _final_response(messages: list[Item], *, completed: bool) -> str | None:
    # Older versions omit the phase. Then only a completed turn shows that the last message is the answer.
    finals = [m.text for m in messages if m.phase == "final_answer" or (m.phase is None and completed)]
    return finals[-1] if finals else None


def _known(usage: object) -> object:
    if not isinstance(usage, dict):
        return usage
    return {name: value for name, value in usage.items() if name in Tokens.model_fields}
