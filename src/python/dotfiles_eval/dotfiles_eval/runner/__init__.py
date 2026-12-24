"""Eval runner backends and Inspect AI orchestration."""

from enum import StrEnum
from pathlib import Path

from dotfiles_eval.record import StagedSkill, TrialRecord
from dotfiles_eval.runner import agy
from dotfiles_eval.runner.codex import run_codex
from dotfiles_eval.runner.inspect import evaluate_task
from dotfiles_eval.schema import load_case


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
) -> int:
    """Execute one eval trial using the selected runner backend."""
    workspace = run / "workspace"
    skill = StagedSkill.load(workspace, load_case((run / "case.toml").read_bytes()).skill.name)

    def execute_agy(prompt: str, record: TrialRecord) -> None:
        try:
            summary = agy.run_agy(prompt, run_dir=run, workspace=workspace, env=env, config=agy_config)
        finally:
            events = run / "agy.jsonl"
            if events.exists():
                agy.fill_record(events.read_bytes(), skill, record)
        if summary.denied_actions:
            names = ", ".join(denied.display_name or denied.action for denied in summary.denied_actions)
            raise DeniedActionError(f"agy denied these actions: {names}. See agy.jsonl and agy.stderr.")

    def execute_codex(prompt: str, record: TrialRecord) -> None:
        run_codex(prompt, run_dir=run, workspace=workspace, env=env, skill=skill, record=record)

    execute = execute_agy if runner is RunnerKind.AGY else execute_codex
    return evaluate_task(run, case, revision, runner_name=runner.value, execute=execute)


__all__ = ["DeniedActionError", "RunnerKind", "agy", "evaluate", "evaluate_task", "run_codex"]
