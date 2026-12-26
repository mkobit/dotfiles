"""Eval runner backends and Inspect AI orchestration."""

from collections.abc import Callable
from enum import StrEnum
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from inspect_ai.util import SandboxEnvironmentSpec

from dotfiles_eval.record import CANDIDATE, StagedSkill, TrialRecord
from dotfiles_eval.runner import agy
from dotfiles_eval.runner.claude import run_claude_in_guest
from dotfiles_eval.runner.codex import run_codex, run_codex_in_guest
from dotfiles_eval.runner.guest import GuestEnvironment, OpenShellConfig, SbxConfig
from dotfiles_eval.runner.guest.signals import stop_signals_interrupt
from dotfiles_eval.runner.inspect import Arm, GuestTrial, evaluate_task
from dotfiles_eval.runner.turn import AGENT_DEFAULT, Effort, ModelChoice, Turn
from dotfiles_eval.schema import load_case


class DeniedActionError(RuntimeError):
    """The agent could not do an action, so the trial cannot show its behavior."""


class RunnerKind(StrEnum):
    """Supported agent CLI runners."""

    AGY = "agy"
    CODEX = "codex"
    CLAUDE = "claude"


class GuestKind(StrEnum):
    """The boundary around the agent. `none` runs it on the host."""

    NONE = "none"
    SBX = "sbx"
    OPENSHELL = "openshell"


# Claude Code runs only in a guest, so it cannot load host skills or rules. agy has no guest yet.
SUPPORTED_GUESTS = {
    RunnerKind.AGY: (GuestKind.NONE,),
    RunnerKind.CODEX: (GuestKind.NONE, GuestKind.SBX),
    RunnerKind.CLAUDE: (GuestKind.OPENSHELL,),
}

# On the host, an agent that goes around a mock can reach the real service.
MOCKS_NEED_A_GUEST = "A case with mocks needs a guest. Use --guest."


def evaluate(
    run: Path,
    case: str,
    revision: str,
    env: dict[str, str],
    *,
    runner: RunnerKind,
    choice: ModelChoice = AGENT_DEFAULT,
    agy_config: agy.Config | None = None,
    guest: GuestKind = GuestKind.NONE,
    openshell: OpenShellConfig | None = None,
    agent_version: str | None = None,
    on_guest_version: Callable[[str], None] | None = None,
    trials: int = 1,
    retries: int = 0,
    other_arms: dict[str, Path] | None = None,
    command_guest: OpenShellConfig | None = None,
) -> int:
    """Execute the eval trials using the selected runner backend.

    `other_arms` has the directory of each arm to compare with the staged files in `run`.
    """
    manifest = load_case((run / "case.toml").read_bytes())
    if guest not in SUPPORTED_GUESTS[runner]:
        raise ValueError(f"The {runner.value} runner cannot run in the {guest.value} guest")
    if manifest.mocks and guest is GuestKind.NONE:
        raise ValueError(MOCKS_NEED_A_GUEST)

    def make_arm(name: str, root: Path) -> Arm:
        skill = StagedSkill.load(
            root / "workspace", manifest.skill.name, [other.name for other in manifest.alternatives]
        )

        def execute_agy(turn: Turn, record: TrialRecord) -> None:
            trial_root = isolated_root / name / turn.trial_dir.name
            trial_root.mkdir(parents=True, exist_ok=True)
            try:
                summary = agy.run_agy(
                    turn,
                    isolated_root=trial_root,
                    env=env,
                    config=agy_config,
                )
            finally:
                events = turn.trial_dir / f"{turn.log_name('agy')}.jsonl"
                if events.exists():
                    agy.fill_record(events.read_bytes(), skill, record)
                    turn.remove_earlier_tokens(record)
                    if record.turns is not None:
                        # agy counts the turns of the full conversation.
                        record.turns -= turn.number - 1
            if summary.denied_actions:
                names = ", ".join(denied.display_name or denied.action for denied in summary.denied_actions)
                raise DeniedActionError(f"agy denied these actions: {names}. See {turn.log_name('agy')}.jsonl.")

        def execute_codex(turn: Turn, record: TrialRecord) -> None:
            run_codex(turn, env=env, skill=skill, record=record)

        async def execute_in_guest(sandbox: GuestEnvironment[Any], turn: Turn, record: TrialRecord) -> None:
            run_agent = run_claude_in_guest if runner is RunnerKind.CLAUDE else run_codex_in_guest
            try:
                await run_agent(sandbox, turn, skill=skill, record=record)
            finally:
                if on_guest_version is not None and record.agent_version is not None:
                    on_guest_version(record.agent_version)

        if guest is GuestKind.SBX:
            spec = SandboxEnvironmentSpec("sbx", SbxConfig(run_dir=str(root), agent="codex"))
            return Arm(name, root, GuestTrial(spec, execute_in_guest, manifest.mocks))
        if guest is GuestKind.OPENSHELL:
            if openshell is None:
                raise ValueError("The openshell guest needs its settings")
            spec = SandboxEnvironmentSpec("openshell", openshell.model_copy(update={"run_dir": str(root)}))
            return Arm(name, root, GuestTrial(spec, execute_in_guest, manifest.mocks))
        return Arm(name, root, execute_agy if runner is RunnerKind.AGY else execute_codex)

    # An agent on the host can also have a guest, for the command checks.
    with (
        stop_signals_interrupt(),
        TemporaryDirectory(prefix="dotfiles-eval-ws.", ignore_cleanup_errors=True) as directory,
    ):
        isolated_root = Path(directory)
        roots = {CANDIDATE: run} | (other_arms or {})
        arms = [make_arm(name, root) for name, root in roots.items()]
        return evaluate_task(
            run,
            case,
            revision,
            arms,
            runner_name=runner.value,
            agent_version=agent_version,
            choice=choice,
            trials=trials,
            retries=retries,
            command_guest=command_guest,
        )


__all__ = [
    "MOCKS_NEED_A_GUEST",
    "SUPPORTED_GUESTS",
    "Arm",
    "DeniedActionError",
    "Effort",
    "GuestKind",
    "GuestTrial",
    "ModelChoice",
    "RunnerKind",
    "agy",
    "evaluate",
    "evaluate_task",
    "run_codex",
]
