"""Report the trials of one eval run. A runner error is not a failed trial."""

from collections import Counter
from dataclasses import dataclass

from dotfiles_eval.record import Outcome, Tokens, TrialRecord


@dataclass(frozen=True)
class TrialResult:
    """The last attempt of one trial."""

    number: int
    record: TrialRecord
    # The last attempt gave no result. The record says why.
    failed_to_run: bool = False
    # Earlier attempts that ended with a runner error.
    retries: int = 0

    @property
    def outcome(self) -> Outcome:
        return Outcome.RUNNER_ERROR if self.failed_to_run else self.record.outcome


def exit_status(results: list[TrialResult]) -> int:
    """Return 0 if each trial passed, 1 if a trial failed, or 2 if a trial has no result."""
    outcomes = {result.outcome for result in results}
    if not outcomes or Outcome.RUNNER_ERROR in outcomes:
        return 2
    return 1 if Outcome.FAIL in outcomes else 0


def report(results: list[TrialResult]) -> str:
    """Give the full record of one trial, or the pass counts of more trials."""
    if len(results) == 1:
        (result,) = results
        retries = [f"  retries after a runner error: {result.retries}"] if result.retries else []
        return "\n".join([result.record.summary(), *retries])
    counts = Counter(result.outcome for result in results)
    scored = [result.record.checks for result in results if result.record.checks is not None]
    lines = [
        f"Trials: {len(results)}",
        f"  passed: {counts[Outcome.PASS]} of {counts[Outcome.PASS] + counts[Outcome.FAIL]} with a result",
        f"  runner errors: {counts[Outcome.RUNNER_ERROR]}, retries: {sum(result.retries for result in results)}",
        *(_trial(result) for result in results),
    ]
    if scored:
        passed = Counter(check.key for checks in scored for check in checks if check.passed)
        lines.append("Checks:")
        lines += [f"  {passed[check.key]} of {len(scored)}: {check.key}" for check in scored[0]]
    return "\n".join(lines)


def _trial(result: TrialResult) -> str:
    def known(value: object) -> str:
        return "unknown" if value is None else str(value)

    record = result.record
    duration = None if record.duration_seconds is None else f"{record.duration_seconds:.0f} s"
    return (
        f"  trial {result.number}: {result.outcome.value.replace('_', ' ')}, tool calls {known(record.tool_calls)}, "
        f"output tokens {known((record.tokens or Tokens()).output_tokens)}, duration {known(duration)}, "
        f"files {known(record.directory)}"
    )
