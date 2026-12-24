"""Read the NDJSON events of `codex exec --json` into a trial record.

Codex changes often. Unknown event types, unknown item types, and extra fields are ignored.
"""

import json

from pydantic import BaseModel, ConfigDict

from dotfiles_eval.record import StagedSkill, Tokens, TrialRecord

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


def read_stream(data: bytes, skill: StagedSkill, record: TrialRecord) -> str | None:
    """Fill the record from the stream. Return why the stream is not a complete trial, if it is not."""
    problems: list[str] = []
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
            if kind == "turn.completed":
                turns += 1
                if event.get("usage") is not None:
                    usage.append(Tokens.model_validate(_known(event["usage"])))
            elif kind == "turn.failed":
                problems.append(f"Codex turn failed: {Failure.model_validate(event.get('error')).message}")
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
    record.tokens = _total(usage)
    record.skill_read = any(
        item.type == "command_execution"
        and item.status == "completed"
        and not item.failed
        and skill.shown_by(item.command, item.aggregated_output)
        for item in actions
    )
    # Older versions omit the phase. Then only a completed turn shows that the last message is the answer.
    finals = [m.text for m in messages.values() if m.phase == "final_answer" or (m.phase is None and turns)]
    record.final_response = finals[-1] if finals else None
    return ". ".join(problems) or None


def _known(usage: object) -> object:
    if not isinstance(usage, dict):
        return usage
    return {name: value for name, value in usage.items() if name in Tokens.model_fields}


def _total(usage: list[Tokens]) -> Tokens | None:
    """Add the counts of all turns. A count that a turn did not report stays unknown."""
    if not usage:
        return None
    totals = {}
    for name in Tokens.model_fields:
        values = [getattr(tokens, name) for tokens in usage]
        totals[name] = None if None in values else sum(values)
    return Tokens(**totals)
