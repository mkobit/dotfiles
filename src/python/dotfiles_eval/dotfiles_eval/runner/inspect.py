"""Shared Inspect AI task wrapper for skill eval runners."""

import asyncio
import sys
from collections.abc import Callable
from pathlib import Path

from inspect_ai import Task, eval
from inspect_ai.dataset import Sample
from inspect_ai.scorer import CORRECT, INCORRECT, Score, Target, accuracy, scorer
from inspect_ai.solver import Generate, TaskState, solver

from dotfiles_eval import checks


def evaluate_task(
    run: Path,
    case: str,
    revision: str,
    *,
    runner_name: str,
    execute: Callable[[str], None],
) -> int:
    """Run an agent callable and score its final workspace inside Inspect AI."""
    workspace = run / "workspace"

    @solver
    def agent_cli():
        async def solve(state: TaskState, generate: Generate) -> TaskState:
            await asyncio.to_thread(execute, state.user_prompt.text)
            return state

        return solve

    def check_workspace() -> Score:
        response = run / "response.txt"
        results = checks.run_checks(run / "case.toml", workspace, response if response.exists() else None)
        lines = []
        for result in results:
            reason = f" ({result.reason})" if result.reason is not None else ""
            lines.append(f"{'Pass' if result.passed else 'Fail'}: {result.key}{reason}")
        return Score(
            value={result.key: CORRECT if result.passed else INCORRECT for result in results},
            explanation="\n".join(lines),
        )

    @scorer(metrics={"*": [accuracy()]})
    def workspace_checks():
        async def score(state: TaskState, target: Target) -> Score:
            return await asyncio.to_thread(check_workspace)

        return score

    logs = eval(
        Task(
            name=case.replace("/", "-"),
            dataset=[Sample(id=case, input=(run / "prompt.txt").read_text(encoding="utf-8"))],
            solver=agent_cli(),
            scorer=workspace_checks(),
            metadata={"revision": revision, "runner": runner_name},
        ),
        model="none",
        log_dir=str(run / "logs"),
        log_format="eval",
        display="plain",
    )
    if not logs or logs[0].status != "success":
        if logs and logs[0].error:
            print(logs[0].error.message, file=sys.stderr)
        print(f"Eval runner ({runner_name}) failed. Check the Inspect log and {runner_name}.stderr.", file=sys.stderr)
        return 2
    samples = logs[0].samples or []
    scores = (samples[0].scores or {}) if samples else {}
    result = scores.get("workspace_checks")
    if result is None or not isinstance(result.value, dict):
        print("Inspect did not record a workspace score.", file=sys.stderr)
        return 2
    return 0 if all(value == CORRECT for value in result.value.values()) else 1
