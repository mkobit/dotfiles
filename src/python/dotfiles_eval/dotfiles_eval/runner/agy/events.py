"""Typed models and parser for `agy --output-format stream-json` NDJSON events."""

import json
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from dotfiles_eval.runner.agy.quota import TokenUsage


class InitPayload(BaseModel):
    """Session metadata emitted in an `init` event."""

    model_config = ConfigDict(strict=True, extra="ignore", frozen=True)

    cwd: str
    tools: list[str]
    permission_mode: str
    model: str | None = None


class InitEvent(BaseModel):
    """First event emitted by `agy --output-format stream-json`."""

    model_config = ConfigDict(strict=True, extra="ignore", frozen=True)

    event: Literal["init"]
    conversation_id: str
    init: InitPayload


class StepUpdatePayload(BaseModel):
    """Incremental progress emitted during an agent turn."""

    model_config = ConfigDict(strict=True, extra="ignore", frozen=True)

    conversation_id: str
    step_index: int
    state: str
    step_type: str
    text_delta: str | None = None
    tool_name: str | None = None
    tool_info: dict[str, Any] | None = None
    duration_seconds: float | None = None
    usage: TokenUsage | None = None


class StepUpdateEvent(BaseModel):
    """Wrapper event for a single step update."""

    model_config = ConfigDict(strict=True, extra="ignore", frozen=True)

    event: Literal["step_update"]
    step_update: StepUpdatePayload


class DeniedAction(BaseModel):
    """One action that headless mode denied because it could not ask for permission."""

    model_config = ConfigDict(strict=True, extra="ignore", frozen=True)

    action: str
    display_name: str | None = None


class ResultPayload(BaseModel):
    """Final turn status, response text, and aggregate token usage."""

    model_config = ConfigDict(strict=True, extra="ignore", frozen=True)

    conversation_id: str
    status: str
    response: str
    duration_seconds: float
    num_turns: int
    usage: TokenUsage
    denied_actions: list[DeniedAction] = []


class ResultEvent(BaseModel):
    """Final event emitted by `agy --output-format stream-json`."""

    model_config = ConfigDict(strict=True, extra="ignore", frozen=True)

    event: Literal["result"]
    result: ResultPayload


type StreamEvent = Annotated[InitEvent | StepUpdateEvent | ResultEvent, Field(discriminator="event")]

_STREAM_EVENT_ADAPTER: TypeAdapter[StreamEvent] = TypeAdapter(StreamEvent)


def parse_stream_line(line: str) -> StreamEvent:
    """Validate one NDJSON line emitted by `agy --output-format stream-json`."""
    return _STREAM_EVENT_ADAPTER.validate_python(json.loads(line))


def parse_stream(text: str) -> list[StreamEvent]:
    """Validate all non-empty NDJSON lines from an `agy.jsonl` stream."""
    return [parse_stream_line(line) for line in text.splitlines() if line.strip()]


def extract_result(events: list[StreamEvent]) -> ResultPayload | None:
    """Return the final result payload from parsed stream events, if present."""
    for event in reversed(events):
        if isinstance(event, ResultEvent):
            return event.result
    return None
