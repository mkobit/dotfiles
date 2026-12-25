"""Define the record of one trial. Each field has the same meaning for all agents.

A field is `None` when the agent did not report it. Zero is an observed count.
The record is in the sample store of the Inspect log, at `RECORD_KEY`.
"""

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Self

from pydantic import BaseModel, ConfigDict

from dotfiles_eval.checks import Result

RECORD_KEY = "trial_record"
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


class DeniedRequest(RecordModel):
    host: str
    reason: str | None = None
    count: int | None = None


class MockCall(RecordModel):
    """One call that the agent made to a mocked command."""

    command: str
    args: list[str]


class TrialRecord(RecordModel):
    """What happened in one trial. The outcome stays a runner error until the checks give a result."""

    outcome: Outcome = Outcome.RUNNER_ERROR
    error: str | None = None
    checks: list[Result] | None = None
    turns: int | None = None
    tool_calls: int | None = None
    failed_calls: int | None = None
    tokens: Tokens | None = None
    duration_seconds: float | None = None
    skill_read: bool | None = None
    final_response: str | None = None
    boundary: str = "none"
    boundary_version: str | None = None
    agent_version: str | None = None
    denied_requests: list[DeniedRequest] | None = None
    mock_calls: list[MockCall] | None = None

    def summary(self) -> str:
        def known(value: object) -> str:
            return "unknown" if value is None else str(value)

        tokens = self.tokens or Tokens()
        passed = None if self.checks is None else f"{sum(c.passed for c in self.checks)} of {len(self.checks)}"
        read = None if self.skill_read is None else "yes" if self.skill_read else "no"
        duration = None if self.duration_seconds is None else f"{self.duration_seconds:.1f} s"
        response = None if self.final_response is None else f"{len(self.final_response)} characters"
        denied = None if self.denied_requests is None else len(self.denied_requests)
        boundary = self.boundary if self.boundary_version is None else f"{self.boundary} {self.boundary_version}"
        token_text = f"input {known(tokens.input_tokens)} (cached {known(tokens.cached_input_tokens)})"
        lines = [
            "Trial record:",
            f"  outcome: {self.outcome.value.replace('_', ' ')}",
            *([f"  error: {self.error}"] if self.error is not None else []),
            f"  checks passed: {known(passed)}",
            f"  boundary: {boundary}",
            f"  agent version: {known(self.agent_version)}",
            f"  denied network hosts: {known(denied)}",
            *([f"  calls to mocked commands: {len(self.mock_calls)}"] if self.mock_calls is not None else []),
            f"  turns: {known(self.turns)}",
            f"  tool calls: {known(self.tool_calls)}, failed: {known(self.failed_calls)}",
            f"  tokens: {token_text}, output {known(tokens.output_tokens)}",
            f"  duration: {known(duration)}",
            f"  skill read: {known(read)}",
            f"  final response: {known(response)}",
        ]
        return "\n".join(lines)


@dataclass(frozen=True)
class StagedSkill:
    """The SKILL.md that the launcher put in the workspace, read before the agent starts."""

    path: str
    lines: frozenset[str]

    @classmethod
    def load(cls, workspace: Path, name: str) -> Self:
        path = f".agents/skills/{name}/SKILL.md"
        text = (workspace / path).read_text(encoding="utf-8")
        return cls(path, frozenset(line.strip() for line in text.splitlines() if len(line.strip()) >= MIN_SKILL_LINE))

    def shown_by(self, command: str, output: str) -> bool:
        """Return whether a command named the file and printed some of its text.

        The exit status is not evidence, because a later part of a compound command can fail.
        """
        return self.path in command and any(line in output for line in self.lines)
