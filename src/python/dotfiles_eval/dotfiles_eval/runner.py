"""Run Codex and score its workspace in Inspect."""

import asyncio
import subprocess
import sys
from pathlib import Path

from inspect_ai import Task, eval
from inspect_ai.dataset import Sample
from inspect_ai.scorer import CORRECT, INCORRECT, Score, Target, accuracy, scorer
from inspect_ai.solver import Generate, TaskState, solver


def evaluate(run: Path, case: str, revision: str, env: dict[str, str], *, runtime: bool) -> int:
    workspace = run / "workspace"

    def run_codex(prompt: str) -> None:
        with (run / "codex.jsonl").open("wb") as events, (run / "codex.stderr").open("wb") as stderr:
            subprocess.run(
                [
                    "codex",
                    "-a",
                    "never",
                    "exec",
                    "--json",
                    "--ephemeral",
                    "--sandbox",
                    "workspace-write",
                    "--skip-git-repo-check",
                    "-c",
                    "sandbox_workspace_write.network_access=false",
                    "-c",
                    'web_search="disabled"',
                    "-",
                ],
                cwd=workspace,
                env=env,
                input=prompt.encode(),
                stdout=events,
                stderr=stderr,
                timeout=600,
                check=True,
            )

    @solver
    def codex_cli():
        async def solve(state: TaskState, generate: Generate) -> TaskState:
            await asyncio.to_thread(run_codex, state.user_prompt.text)
            return state

        return solve

    def run_grader() -> Score:
        args = [str(workspace)] if runtime else [str(run / "case.toml"), str(workspace)]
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
            solver=codex_cli(),
            scorer=workspace_checks(),
            metadata={"revision": revision},
        ),
        model="none",
        log_dir=str(run / "logs"),
        log_format="eval",
        display="plain",
    )
    if not logs or logs[0].status != "success":
        print("Eval runner failed. Check the Inspect log and codex.stderr.", file=sys.stderr)
        return 2
    samples = logs[0].samples or []
    scores = (samples[0].scores or {}) if samples else {}
    result = scores.get("workspace_checks")
    if result is None:
        print("Inspect did not record a workspace score.", file=sys.stderr)
        return 2
    return 0 if result.value == CORRECT else 1
