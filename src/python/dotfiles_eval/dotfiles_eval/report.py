"""Report the trials of one eval run. A runner error is not a failed trial."""

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from statistics import median

from dotfiles_eval.record import CANDIDATE, Outcome, Tokens, TrialRecord


@dataclass(frozen=True)
class TrialResult:
    """The last attempt of one trial."""

    arm: str
    number: int
    record: TrialRecord
    # The last attempt gave no result. The record says why.
    failed_to_run: bool = False
    # Earlier attempts that ended with a runner error.
    retries: int = 0

    @property
    def outcome(self) -> Outcome:
        return Outcome.RUNNER_ERROR if self.failed_to_run else self.record.outcome


COSTS: dict[str, Callable[[TrialRecord], float | None]] = {
    "turns": lambda record: record.turns,
    "tool calls": lambda record: record.tool_calls,
    "input tokens": lambda record: (record.tokens or Tokens()).input_tokens,
    "output tokens": lambda record: (record.tokens or Tokens()).output_tokens,
    "seconds": lambda record: record.duration_seconds,
}


def exit_status(results: list[TrialResult]) -> int:
    """Return 0 if each candidate trial passed, 1 if one failed, or 2 if a trial of any arm has no result."""
    if not results or any(result.outcome is Outcome.RUNNER_ERROR for result in results):
        return 2
    return int(any(result.outcome is Outcome.FAIL for result in results if result.arm == CANDIDATE))


def report(results: list[TrialResult]) -> str:
    """Give the full record of one trial, or the pass counts of more trials."""
    if len(results) == 1:
        (result,) = results
        retries = [f"  retries after a runner error: {result.retries}"] if result.retries else []
        return "\n".join([result.record.summary(), *retries])
    arms = {name: [r for r in results if r.arm == name] for name in dict.fromkeys(r.arm for r in results)}
    lines = [line for name, trials in arms.items() for line in _arm(name, trials)]
    candidate = _passed_checks(arms.get(CANDIDATE, []))
    if len(arms) == 1:
        return "\n".join([*lines, "Checks:", *(f"  {count}: {key}" for key, count in candidate.items())])
    lines += _costs(arms)
    for name, trials in arms.items():
        if name == CANDIDATE:
            continue
        other = _passed_checks(trials)
        changed = [key for key in candidate if key in other and candidate[key] != other[key]]
        lines.append(f"Checks with a different result, {CANDIDATE} and {name}:")
        lines += [f"  {candidate[key]} and {other[key]}: {key}" for key in changed] or ["  none"]
    return "\n".join(lines)


def _arm(name: str, results: list[TrialResult]) -> list[str]:
    counts = Counter(result.outcome for result in results)
    return [
        f"Trials of {name}: {len(results)}",
        f"  passed: {counts[Outcome.PASS]} of {counts[Outcome.PASS] + counts[Outcome.FAIL]} with a result",
        f"  runner errors: {counts[Outcome.RUNNER_ERROR]}, retries: {sum(result.retries for result in results)}",
        *(_trial(result) for result in results),
    ]


def _trial(result: TrialResult) -> str:
    record = result.record
    costs = ", ".join(f"{label} {_known(COSTS[label](record))}" for label in ("tool calls", "output tokens", "seconds"))
    files = "unknown" if record.directory is None else record.directory
    return f"  trial {result.number}: {result.outcome.value.replace('_', ' ')}, {costs}, files {files}"


def _known(value: float | None) -> str:
    return "unknown" if value is None else f"{value:.0f}"


def _passed_checks(results: list[TrialResult]) -> dict[str, str]:
    """Return how many of the trials with a result passed each check."""
    scored = [result.record.checks for result in results if result.record.checks is not None]
    if not scored:
        return {}
    passed = Counter(check.key for checks in scored for check in checks if check.passed)
    return {check.key: f"{passed[check.key]} of {len(scored)}" for check in scored[0]}


def _costs(arms: dict[str, list[TrialResult]]) -> list[str]:
    """Return a table with the median of each cost, for the trials with a result."""
    rows = [["Median", *COSTS]]
    for name, results in arms.items():
        row = [name]
        for cost in COSTS.values():
            values = [cost(result.record) for result in results if result.outcome is not Outcome.RUNNER_ERROR]
            known = [value for value in values if value is not None]
            row.append(_known(median(known) if known and len(known) == len(values) else None))
        rows.append(row)
    widths = [max(len(row[column]) for row in rows) for column in range(len(rows[0]))]
    return ["  ".join(cell.ljust(width) for cell, width in zip(row, widths, strict=True)).rstrip() for row in rows]
