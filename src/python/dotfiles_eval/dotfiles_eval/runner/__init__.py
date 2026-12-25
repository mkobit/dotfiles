"""Eval runner backends and Inspect AI orchestration."""

from collections.abc import Callable
from enum import StrEnum
from pathlib import Path
from typing import Any

from inspect_ai.util import SandboxEnvironmentSpec

from dotfiles_eval.record import StagedSkill, TrialRecord
from dotfiles_eval.runner import agy
from dotfiles_eval.runner.codex import run_codex, run_codex_in_guest
from dotfiles_eval.runner.guest import GuestEnvironment, SbxConfig
from dotfiles_eval.runner.inspect import GuestTrial, evaluate_task
from dotfiles_eval.schema import load_case


class DeniedActionError(RuntimeError):
    """The agent could not do an action, so the trial cannot show its behavior."""


class RunnerKind(StrEnum):
    """Supported agent CLI runners."""

    AGY = "agy"
    CODEX = "codex"


class GuestKind(StrEnum):
    """The boundary around the agent. `none` runs it on the host."""

    NONE = "none"
    SBX = "sbx"
    OPENSHELL = "openshell"


# Claude Code will use OpenShell. agy has no guest yet.
SUPPORTED_GUESTS = {
    RunnerKind.AGY: (GuestKind.NONE,),
    RunnerKind.CODEX: (GuestKind.NONE, GuestKind.SBX),
}


def evaluate(
    run: Path,
    case: str,
    revision: str,
    env: dict[str, str],
    *,
    runner: RunnerKind = RunnerKind.AGY,
    agy_config: agy.Config | None = None,
    guest: GuestKind = GuestKind.NONE,
    agent_version: str | None = None,
    on_guest_version: Callable[[str], None] | None = None,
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

    async def execute_codex_in_guest(sandbox: GuestEnvironment[Any], prompt: str, record: TrialRecord) -> None:
        try:
            await run_codex_in_guest(sandbox, prompt, run_dir=run, skill=skill, record=record)
        finally:
            if on_guest_version is not None and record.agent_version is not None:
                on_guest_version(record.agent_version)

    if guest not in SUPPORTED_GUESTS[runner]:
        raise ValueError(f"The {runner.value} runner cannot run in the {guest.value} guest")
    execute = execute_agy if runner is RunnerKind.AGY else execute_codex
    if guest is GuestKind.SBX:
        spec = SandboxEnvironmentSpec("sbx", SbxConfig(run_dir=str(run), agent="codex"))
        execute = GuestTrial(spec, execute_codex_in_guest)
    return evaluate_task(run, case, revision, runner_name=runner.value, execute=execute, agent_version=agent_version)


__all__ = [
    "SUPPORTED_GUESTS",
    "DeniedActionError",
    "GuestKind",
    "GuestTrial",
    "RunnerKind",
    "agy",
    "evaluate",
    "evaluate_task",
    "run_codex",
]
