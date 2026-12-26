"""Read the events of `claude --print --output-format stream-json` into a trial record.

Claude Code changes often. Unknown event types, unknown content blocks, and extra fields are ignored.
"""

import json
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ConfigDict

from dotfiles_eval.record import StagedSkill, Tokens, TurnRecord
from dotfiles_eval.runner.limits import raise_claude_limit

CONFIG_DIR = "/tmp/claude-config"  # noqa: S108 -- a path in the disposable guest, not on the host


class EventModel(BaseModel):
    model_config = ConfigDict(strict=True, extra="ignore", frozen=True)


class ToolUse(EventModel):
    id: str
    name: str
    input: dict[str, Any]


class ToolResult(EventModel):
    tool_use_id: str
    content: str | list[dict[str, Any]] = ""
    is_error: bool | None = None

    @property
    def text(self) -> str:
        if isinstance(self.content, str):
            return self.content
        return "\n".join(str(block.get("text", "")) for block in self.content)


class Usage(EventModel):
    input_tokens: int
    cache_creation_input_tokens: int | None = None
    cache_read_input_tokens: int | None = None
    output_tokens: int
    output_tokens_details: dict[str, Any] | None = None


class RateLimit(EventModel):
    status: str
    errorCode: str | None = None  # noqa: N815 -- the name in the event


class ResultEvent(EventModel):
    subtype: str
    is_error: bool
    result: str | None = None
    errors: list[str] = []
    session_id: str | None = None
    usage: Usage | None = None

    @property
    def message(self) -> str:
        return self.result or ". ".join(self.errors)


@dataclass
class Trace:
    """What the events of one stream show."""

    calls: dict[str, ToolUse] = field(default_factory=dict)
    results: dict[str, ToolResult] = field(default_factory=dict)
    parents: set[str] = field(default_factory=set)
    finals: list[ResultEvent] = field(default_factory=list)
    models: list[str] = field(default_factory=list)
    credits_required: bool = False

    def add(self, event: dict[str, Any]) -> None:
        if event["type"] == "result":
            self.finals.append(ResultEvent.model_validate(event))
        elif event["type"] == "rate_limit_event":
            info = RateLimit.model_validate(event.get("rate_limit_info"))
            self.credits_required = info.status == "rejected" and info.errorCode == "credits_required"
        elif event["type"] in {"assistant", "user"}:
            if event.get("parent_tool_use_id") is not None:
                self.parents.add(event["parent_tool_use_id"])
            elif event["type"] == "assistant":
                self._add_model(event)
            for block in _blocks(event):
                if block.get("type") == "tool_use":
                    call = ToolUse.model_validate(block)
                    self.calls[call.id] = call
                elif block.get("type") == "tool_result":
                    result = ToolResult.model_validate(block)
                    self.results[result.tool_use_id] = result

    def _add_model(self, event: dict[str, Any]) -> None:
        message = event.get("message")
        model = message.get("model") if isinstance(message, dict) else None
        # Claude Code writes some messages itself, for example an API error.
        if isinstance(model, str) and model != "<synthetic>" and model not in self.models:
            self.models.append(model)


def read_stream(data: bytes, skill: StagedSkill, record: TurnRecord) -> str | None:
    """Fill the record from the stream. Return why the stream is not a complete trial, if it is not.

    Raise `UsageLimitError` after that if the account has no more usage.
    """
    problems: list[str] = []
    trace = Trace()
    events = 0
    for number, line in enumerate(data.split(b"\n"), 1):
        if not line.strip():
            continue
        try:
            event = json.loads(line)
            kind = event["type"]
        except ValueError, KeyError, TypeError:
            problems.append(f"Line {number} of claude.jsonl is not a JSON event")
            continue
        events += 1
        try:
            trace.add(event)
        except ValueError:
            problems.append(f"Line {number} of claude.jsonl has an unexpected {kind} shape")
    if not events:
        return ". ".join(problems) or "claude.jsonl is empty"
    problems += [f"Claude Code failed ({f.subtype}): {f.message}" for f in trace.finals if f.is_error]
    completed = [final for final in trace.finals if not final.is_error]
    if not completed and not problems:
        problems.append("claude.jsonl has no completed turn")
    # A subagent call is a wrapper around the calls of the subagent.
    actions = [key for key in trace.calls if key not in trace.parents]
    record.turns = len(completed)
    record.models = trace.models or None
    record.tool_calls = len(actions)
    record.failed_calls = sum(trace.results[key].is_error is True for key in actions if key in trace.results)
    answered = [(call, trace.results[key]) for key, call in trace.calls.items() if key in trace.results]
    record.add_skill_reads(skill, lambda staged: any(_shows_skill(call, result, staged) for call, result in answered))
    if trace.finals:
        record.tokens = _tokens(trace.finals[-1].usage)
        record.session_id = trace.finals[-1].session_id
    if completed:
        record.final_response = completed[-1].result
    if trace.finals and trace.finals[-1].is_error:
        raise_claude_limit(trace.finals[-1].message, credits_required=trace.credits_required)
    return ". ".join(problems) or None


def _blocks(event: dict[str, Any]) -> list[dict[str, Any]]:
    message = event.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    return [block for block in content if isinstance(block, dict)] if isinstance(content, list) else []


def _shows_skill(call: ToolUse, result: ToolResult, skill: StagedSkill) -> bool:
    if call.name == "Skill":
        return result.is_error is not True and call.input.get("skill") == skill.name
    source = str(call.input.get("file_path") or call.input.get("command") or "")
    return skill.shown_by(source.replace(f"{CONFIG_DIR}/skills/", ".agents/skills/"), result.text)


def _tokens(usage: Usage | None) -> Tokens | None:
    """Claude Code counts cache reads and writes apart from the input. The record counts them as input."""
    if usage is None:
        return None
    cached, written = usage.cache_read_input_tokens, usage.cache_creation_input_tokens
    thinking = (usage.output_tokens_details or {}).get("thinking_tokens")
    return Tokens(
        input_tokens=None if cached is None or written is None else usage.input_tokens + cached + written,
        cached_input_tokens=cached,
        cache_write_input_tokens=written,
        output_tokens=usage.output_tokens,
        reasoning_output_tokens=thinking if isinstance(thinking, int) else None,
    )
