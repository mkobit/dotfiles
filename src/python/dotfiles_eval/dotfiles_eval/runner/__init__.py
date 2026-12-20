"""Eval runner backends and Inspect AI orchestration."""

from enum import StrEnum
from pathlib import Path

from dotfiles_eval.runner import agy
from dotfiles_eval.runner.codex import run_codex
from dotfiles_eval.runner.inspect import evaluate_task


class RunnerKind(StrEnum):
    """Supported agent CLI runners."""

    AGY = "agy"
    CODEX = "codex"


def evaluate(
    run: Path,
    case: str,
    revision: str,
    env: dict[str, str],
    *,
    runner: RunnerKind = RunnerKind.AGY,
    agy_config: agy.Config | None = None,
    runtime: bool = False,
) -> tuple[int, agy.ExecutionSummary | None]:
    """Execute one eval trial using the selected runner backend."""
    workspace = run / "workspace"
    summary: agy.ExecutionSummary | None = None

    if runner is RunnerKind.AGY:

        def execute_agy(prompt: str) -> None:
            nonlocal summary
            summary = agy.run_agy(prompt, run_dir=run, workspace=workspace, env=env, config=agy_config)

        code = evaluate_task(run, case, revision, env, runner_name=runner.value, execute=execute_agy, runtime=runtime)
        return code, summary

    def execute_codex(prompt: str) -> None:
        run_codex(prompt, run_dir=run, workspace=workspace, env=env)

    code = evaluate_task(run, case, revision, env, runner_name=runner.value, execute=execute_codex, runtime=runtime)
    return code, None


__all__ = ["RunnerKind", "agy", "evaluate", "evaluate_task", "run_codex"]
