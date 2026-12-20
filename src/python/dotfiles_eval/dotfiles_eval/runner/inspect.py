"""Shared Inspect AI task wrapper for skill eval runners."""

import asyncio
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from inspect_ai import Task, eval
from inspect_ai.dataset import Sample
from inspect_ai.scorer import CORRECT, INCORRECT, Score, Target, accuracy, scorer
from inspect_ai.solver import Generate, TaskState, solver


def evaluate_task(
    run: Path,
    case: str,
    revision: str,
    env: dict[str, str],
    *,
    runner_name: str,
    execute: Callable[[str], None],
    runtime: bool,
) -> int:
    """Run an agent callable and score its final workspace inside Inspect AI."""
    workspace = run / "workspace"

    @solver
    def agent_cli():
        async def solve(state: TaskState, generate: Generate) -> TaskState:
            await asyncio.to_thread(execute, state.user_prompt.text)
            return state

        return solve

    def run_grader() -> Score:
        if runtime:
            args = [str(workspace)]
        else:
            args = [str(run / "case.toml"), str(workspace)]
            response_file = run / "response.txt"
            if response_file.exists():
                args.append(str(response_file))
        result = subprocess.run(
            [sys.executable, "-I", str(run / "grade_workspace.py"), *args],
            cwd=run,
            env=env,
            capture_output=True,
            encoding="utf-8",
            timeout=90,
            check=False,
        )
        explanation = (result.stdout + result.stderr).strip()
        if result.returncode not in (0, 1):
            raise RuntimeError(f"Workspace grader exited {result.returncode}: {explanation}")
        return Score(value=CORRECT if result.returncode == 0 else INCORRECT, explanation=explanation)

    @scorer(metrics=[accuracy()])
    def workspace_checks():
        async def score(state: TaskState, target: Target) -> Score:
            return await asyncio.to_thread(run_grader)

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
        print(f"Eval runner ({runner_name}) failed. Check the Inspect log and {runner_name}.stderr.", file=sys.stderr)
        return 2
    samples = logs[0].samples or []
    scores = (samples[0].scores or {}) if samples else {}
    result = scores.get("workspace_checks")
    if result is None:
        print("Inspect did not record a workspace score.", file=sys.stderr)
        return 2
    return 0 if result.value == CORRECT else 1
