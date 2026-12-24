"""Eval runner backends and Inspect AI orchestration."""

from enum import StrEnum
from pathlib import Path

from dotfiles_eval.runner import agy
from dotfiles_eval.runner.codex import run_codex
from dotfiles_eval.runner.inspect import evaluate_task


class DeniedActionError(RuntimeError):
    """The agent could not do an action, so the trial cannot show its behavior."""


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
) -> tuple[int, agy.ExecutionSummary | None]:
    """Execute one eval trial using the selected runner backend."""
    workspace = run / "workspace"
    summary: agy.ExecutionSummary | None = None

    if runner is RunnerKind.AGY:

        def execute_agy(prompt: str) -> None:
            nonlocal summary
            summary = agy.run_agy(prompt, run_dir=run, workspace=workspace, env=env, config=agy_config)
            if summary.denied_actions:
                names = ", ".join(denied.display_name or denied.action for denied in summary.denied_actions)
                raise DeniedActionError(f"agy denied these actions: {names}. See agy.jsonl and agy.stderr.")

        code = evaluate_task(run, case, revision, runner_name=runner.value, execute=execute_agy)
        return code, summary

    def execute_codex(prompt: str) -> None:
        run_codex(prompt, run_dir=run, workspace=workspace, env=env)

    code = evaluate_task(run, case, revision, runner_name=runner.value, execute=execute_codex)
    return code, None


__all__ = ["DeniedActionError", "RunnerKind", "agy", "evaluate", "evaluate_task", "run_codex"]
