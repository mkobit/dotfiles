"""Define the record of one trial. Each field has the same meaning for all agents.

A field is `None` when the agent did not report it. Zero is an observed count.
The record is in the sample store of the Inspect log, at `RECORD_KEY`.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Self

from pydantic import BaseModel, ConfigDict

from dotfiles_eval.checks import Result

RECORD_KEY = "trial_record"
# The arm with the skill from the selected revision. Other arms compare with it.
CANDIDATE = "candidate"
# Shorter lines, such as `---`, also occur in the output of commands that do not read the skill.
MIN_SKILL_LINE = 8


class Outcome(StrEnum):
    PASS = "pass"
    FAIL = "fail"
    RUNNER_ERROR = "runner_error"


class RecordModel(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", validate_assignment=True)


class Tokens(RecordModel):
    """Token counts. Cached tokens are part of the input. Reasoning tokens are part of the output."""

    input_tokens: int | None = None
    cached_input_tokens: int | None = None
    cache_write_input_tokens: int | None = None
    output_tokens: int | None = None
    reasoning_output_tokens: int | None = None

    @classmethod
    def total(cls, usage: list[Self]) -> Self | None:
        """Add counts. A count that one item did not report stays unknown."""
        if not usage:
            return None
        totals = {}
        for name in cls.model_fields:
            values = [getattr(tokens, name) for tokens in usage]
            totals[name] = None if None in values else sum(values)
        return cls(**totals)

    def minus(self, other: Self) -> Self:
        """Subtract counts. A count that is unknown on one side stays unknown."""
        counts = {}
        for name in type(self).model_fields:
            mine, theirs = getattr(self, name), getattr(other, name)
            counts[name] = None if mine is None or theirs is None else mine - theirs
        return type(self)(**counts)


class DeniedRequest(RecordModel):
    host: str
    reason: str | None = None
    count: int | None = None


class MockCall(RecordModel):
    """One call that the agent made to a mocked command."""

    command: str
    args: list[str]


class TurnRecord(RecordModel):
    """What the agent did after one user turn. The adapter fills it."""

    error: str | None = None
    turns: int | None = None
    tool_calls: int | None = None
    failed_calls: int | None = None
    tokens: Tokens | None = None
    duration_seconds: float | None = None
    # Whether the agent read the skill under test, and the names of all staged skills that it read.
    skill_read: bool | None = None
    skills_loaded: list[str] | None = None
    final_response: str | None = None
    # The models that the main agent used, in order of first use.
    models: list[str] | None = None
    mock_calls: list[MockCall] | None = None
    # The agent session, which the next turn resumes.
    session_id: str | None = None

    def add_skill_reads(self, skill: StagedSkill, shows: Callable[[StagedSkill], bool]) -> None:
        """Record which staged skills the event stream shows."""
        self.skill_read = shows(skill)
        self.skills_loaded = [staged.name for staged in (skill, *skill.alternatives) if shows(staged)]


class TrialRecord(TurnRecord):
    """What happened in one trial. The outcome stays a runner error until the checks give a result.

    The fields of `TurnRecord` cover all turns. `turn_records` has the values of each turn.
    """

    outcome: Outcome = Outcome.RUNNER_ERROR
    arm: str = CANDIDATE
    # Where the files of this trial are, relative to the run directory.
    directory: str | None = None
    checks: list[Result] | None = None
    turn_records: list[TurnRecord] = []
    boundary: str = "none"
    boundary_version: str | None = None
    agent_version: str | None = None
    # What the user selected. `None` is the default of the agent.
    selected_model: str | None = None
    selected_effort: str | None = None
    denied_requests: list[DeniedRequest] | None = None

    def add_turn(self, turn: TurnRecord) -> None:
        """Keep the record of one turn and update the values for all turns."""
        self.turn_records = [*self.turn_records, turn]
        self.turns = _sum([t.turns for t in self.turn_records])
        self.tool_calls = _sum([t.tool_calls for t in self.turn_records])
        self.failed_calls = _sum([t.failed_calls for t in self.turn_records])
        usage = [t.tokens for t in self.turn_records if t.tokens is not None]
        self.tokens = Tokens.total(usage) if len(usage) == len(self.turn_records) else None
        reads = [t.skill_read for t in self.turn_records]
        self.skill_read = True if True in reads else None if None in reads else False
        loaded = [t.skills_loaded for t in self.turn_records]
        names = list(dict.fromkeys(name for part in loaded for name in part or []))
        self.skills_loaded = names if names or None not in loaded else None
        self.final_response = turn.final_response
        models = [t.models for t in self.turn_records if t.models is not None]
        known = len(models) == len(self.turn_records)
        self.models = list(dict.fromkeys(name for part in models for name in part)) if known else None
        self.session_id = turn.session_id
        calls = [t.mock_calls for t in self.turn_records if t.mock_calls is not None]
        self.mock_calls = [call for part in calls for call in part] if calls else None

    def summary(self) -> str:
        def known(value: object) -> str:
            return "unknown" if value is None else str(value)

        tokens = self.tokens or Tokens()
        passed = None if self.checks is None else f"{sum(c.passed for c in self.checks)} of {len(self.checks)}"
        read = None if self.skill_read is None else "yes" if self.skill_read else "no"
        loaded = None if self.skills_loaded is None else ", ".join(self.skills_loaded) or "none seen"
        duration = None if self.duration_seconds is None else f"{self.duration_seconds:.1f} s"
        response = None if self.final_response is None else f"{len(self.final_response)} characters"
        denied = None if self.denied_requests is None else len(self.denied_requests)
        boundary = self.boundary if self.boundary_version is None else f"{self.boundary} {self.boundary_version}"
        token_text = f"input {known(tokens.input_tokens)} (cached {known(tokens.cached_input_tokens)})"
        models = None if self.models is None else ", ".join(self.models)
        lines = [
            "Trial record:",
            f"  outcome: {self.outcome.value.replace('_', ' ')}",
            *([f"  error: {self.error}"] if self.error is not None else []),
            f"  files: {known(self.directory)}",
            f"  checks passed: {known(passed)}",
            f"  boundary: {boundary}",
            f"  agent version: {known(self.agent_version)}",
            f"  model: {known(models)}, effort: {self.selected_effort or 'agent default'}",
            f"  denied network hosts: {known(denied)}",
            *([f"  calls to mocked commands: {len(self.mock_calls)}"] if self.mock_calls is not None else []),
            f"  turns: {known(self.turns)}",
            f"  tool calls: {known(self.tool_calls)}, failed: {known(self.failed_calls)}",
            f"  tokens: {token_text}, output {known(tokens.output_tokens)}",
            f"  duration: {known(duration)}",
            f"  skill read: {known(read)}",
            f"  staged skills loaded: {known(loaded)}",
            f"  final response: {known(response)}",
        ]
        if len(self.turn_records) > 1:
            lines += [
                f"  turn {number}: tool calls {known(turn.tool_calls)}, "
                f"output tokens {known(turn.tokens.output_tokens if turn.tokens else None)}, "
                f"response {known(None if turn.final_response is None else len(turn.final_response))} characters"
                for number, turn in enumerate(self.turn_records, 1)
            ]
        return "\n".join(lines)


def _sum(values: list[int | None]) -> int | None:
    known = [value for value in values if value is not None]
    return sum(known) if len(known) == len(values) else None


@dataclass(frozen=True)
class StagedSkill:
    """The SKILL.md that the launcher put in the workspace, read before the agent starts."""

    path: str
    lines: frozenset[str]
    # False in an arm that runs without the skill.
    present: bool = True
    # The other staged skills that the agent can select.
    alternatives: tuple[StagedSkill, ...] = ()

    @property
    def name(self) -> str:
        return Path(self.path).parent.name

    @classmethod
    def load(cls, workspace: Path, name: str, alternatives: Iterable[str] = ()) -> Self:
        others = tuple(cls.load(workspace, other) for other in alternatives)
        path = f".agents/skills/{name}/SKILL.md"
        if not (workspace / path).exists():
            return cls(path, frozenset(), present=False, alternatives=others)
        text = (workspace / path).read_text(encoding="utf-8")
        lines = frozenset(line.strip() for line in text.splitlines() if len(line.strip()) >= MIN_SKILL_LINE)
        return cls(path, lines, alternatives=others)

    def shown_by(self, command: str, output: str) -> bool:
        """Return whether a command named the file and printed some of its text.

        The exit status is not evidence, because a later part of a compound command can fail.
        """
        return self.path in command and any(line in output for line in self.lines)
