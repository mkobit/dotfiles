"""Shared Inspect AI task wrapper for skill eval runners."""

import asyncio
import json
import shutil
import sys
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from inspect_ai import Task, eval
from inspect_ai.dataset import Sample
from inspect_ai.log import EvalLog, EvalSample
from inspect_ai.model import ChatMessageUser
from inspect_ai.scorer import CORRECT, INCORRECT, Score, Target, accuracy, scorer
from inspect_ai.solver import Generate, TaskState, solver
from inspect_ai.util import SandboxEnvironmentSpec, sandbox

from dotfiles_eval import checks
from dotfiles_eval.record import CANDIDATE, RECORD_KEY, Outcome, Tokens, TrialRecord, TurnRecord
from dotfiles_eval.report import TrialResult, exit_status, report
from dotfiles_eval.runner.guest import GuestEnvironment, GuestError, mocks
from dotfiles_eval.runner.turn import AGENT_DEFAULT, ModelChoice, Turn
from dotfiles_eval.schema import Mock, PortableCase, load_case

# Has one directory for each turn, as the check engine reads it.
TURNS_NAME = "turns"
TRIALS_NAME = "trials"
# Each guest uses memory of the host, and all trials share one membership limit.
MAX_PARALLEL_TRIALS = 3


@dataclass(frozen=True)
class GuestTrial:
    """An agent run in a new guest. `sandbox` selects and configures the guest."""

    sandbox: SandboxEnvironmentSpec
    execute: Callable[[GuestEnvironment[Any], Turn, TrialRecord], Awaitable[None]]
    mocks: list[Mock] = field(default_factory=list)


@dataclass(frozen=True)
class Arm:
    """One variant of the trial. The arms of a run differ only in the staged skill."""

    name: str
    # Has the staged `workspace/` and gets the trials. It is in the run directory, or is the run directory.
    root: Path
    # Runs one user turn. A plain callable runs on the host.
    execute: Callable[[Turn, TrialRecord], None] | GuestTrial


def _save(state: TaskState, record: TrialRecord) -> None:
    state.store.set(RECORD_KEY, record.model_dump(mode="json"))


def _load(store: object) -> TrialRecord:
    return TrialRecord.model_validate_json(json.dumps(store))


def _new_trial_dir(root: Path, epoch: int) -> Path:
    """Copy the staged workspace for one attempt. A retry keeps the files of the attempt before it."""
    trials = root / TRIALS_NAME
    trials.mkdir(exist_ok=True)
    trial = trials / str(epoch)
    retry = 0
    while trial.exists():
        retry += 1
        trial = trials / f"{epoch}-retry-{retry}"
    trial.mkdir()
    shutil.copytree(root / "workspace", trial / "workspace", symlinks=True)
    return trial


def _describe(error: Exception) -> str:
    return f"{type(error).__name__}: {error}"


def _keep_turn(trial_dir: Path, part: TrialRecord, number: int) -> Path:
    """Save the response and the calls of one turn for the check engine. Return the directory."""
    directory = trial_dir / TURNS_NAME / str(number)
    directory.mkdir(parents=True)
    if part.final_response is not None:
        (directory / "response.txt").write_text(part.final_response, encoding="utf-8")
    if part.mock_calls is not None:
        lines = [call.model_dump_json() + "\n" for call in part.mock_calls]
        (directory / mocks.CALLS_NAME).write_text("".join(lines), encoding="utf-8")
    return directory


async def _run_turns(
    case: PortableCase,
    record: TrialRecord,
    trial_dir: Path,
    execute: Callable[[Turn, TrialRecord], Awaitable[None]],
    snapshot: Callable[[Path], Awaitable[None]],
    choice: ModelChoice,
) -> None:
    """Send each user turn to one agent session. An error stops the trial, because later turns need the session."""
    prompts = case.prompts
    session_id = None
    for number, prompt in enumerate(prompts, 1):
        # A turn without a response must not leave the response of the turn before it.
        (trial_dir / "response.txt").unlink(missing_ok=True)
        used = None
        if number > 1:
            used = Tokens.total([part.tokens or Tokens() for part in record.turn_records])
        turn = Turn(prompt, trial_dir, number, len(prompts) > 1, session_id, used, choice)
        # The adapter also reports the agent version, which belongs to the trial.
        part = TrialRecord()
        start = time.monotonic()
        try:
            await execute(turn, part)
            if session_id is not None and part.session_id != session_id:
                raise RuntimeError(f"Turn {number} did not resume session {session_id}")
            if number < len(prompts) and part.session_id is None:
                raise RuntimeError(f"Turn {number} did not report a session to resume")
            directory = _keep_turn(trial_dir, part, number)
            if case.needs_snapshots:
                await snapshot(directory / "workspace")
        except Exception as error:
            part.error = _describe(error)
            raise
        finally:
            part.duration_seconds = time.monotonic() - start
            record.agent_version = part.agent_version or record.agent_version
            record.add_turn(TurnRecord(**{name: getattr(part, name) for name in TurnRecord.model_fields}))
        session_id = part.session_id


async def _run_on_host(
    execute: Callable[[Turn, TrialRecord], None],
    case: PortableCase,
    record: TrialRecord,
    trial_dir: Path,
    choice: ModelChoice,
) -> None:
    async def in_thread(turn: Turn, part: TrialRecord) -> None:
        await asyncio.to_thread(execute, turn, part)

    async def snapshot(target: Path) -> None:
        await asyncio.to_thread(shutil.copytree, trial_dir / "workspace", target, symlinks=True)

    await _run_turns(case, record, trial_dir, in_thread, snapshot, choice)


async def _run_in_guest(
    trial: GuestTrial, case: PortableCase, record: TrialRecord, trial_dir: Path, choice: ModelChoice
) -> None:
    guest = sandbox().as_type(GuestEnvironment)
    guest.evidence_dir = trial_dir
    workspace = trial_dir / "workspace"
    record.boundary = guest.boundary
    record.boundary_version = guest.version

    async def execute(turn: Turn, part: TrialRecord) -> None:
        try:
            await trial.execute(guest, turn, part)
        finally:
            if trial.mocks:
                # The guest keeps one list for all turns.
                calls = await mocks.collect(guest, trial_dir)
                part.mock_calls = calls[len(record.mock_calls or []) :]

    async def snapshot(target: Path) -> None:
        target.mkdir()
        await guest.copy_out(target)

    try:
        if trial.mocks:
            await mocks.install(guest, trial.mocks)
        try:
            await _run_turns(case, record, trial_dir, execute, snapshot, choice)
        except Exception:
            # Keep what the agent changed, but report why the agent run failed.
            try:
                await guest.copy_out(workspace)
            except (GuestError, OSError) as error:
                print(f"Cannot copy the workspace out of {guest.name}: {error}", file=sys.stderr)
            raise
        await guest.copy_out(workspace)
    finally:
        record.denied_requests = await guest.denied_requests()


def _record_of(sample: EvalSample) -> TrialRecord:
    """Return the record of the last attempt. A guest that did not start leaves only the error."""
    if RECORD_KEY in sample.store:
        return _load(sample.store[RECORD_KEY])
    return TrialRecord(error=None if sample.error is None else sample.error.message)


def _finish(logs: list[EvalLog], runner_name: str) -> int:
    """Print the report and return the exit status."""
    if not logs or logs[0].status != "success":
        if logs and logs[0].error:
            print(logs[0].error.message, file=sys.stderr)
        print(f"Eval runner ({runner_name}) failed. Check the Inspect log.", file=sys.stderr)
        return 2
    samples = sorted(logs[0].samples or [], key=lambda sample: sample.epoch)
    arms = list(dict.fromkeys(str(sample.id) for sample in logs[0].samples or []))
    results = [
        TrialResult(
            str(sample.id), sample.epoch, _record_of(sample), sample.error is not None, len(sample.error_retries or [])
        )
        for sample in samples
    ]
    results.sort(key=lambda result: (result.arm != CANDIDATE, arms.index(result.arm)))
    print(report(results))
    for result in results:
        if result.failed_to_run:
            print(f"Trial {result.number} ({result.arm}) has a runner error: {result.record.error}", file=sys.stderr)
    return exit_status(results)


def evaluate_task(
    run: Path,
    case: str,
    revision: str,
    arms: list[Arm],
    *,
    runner_name: str,
    agent_version: str | None = None,
    choice: ModelChoice = AGENT_DEFAULT,
    trials: int = 1,
    retries: int = 0,
) -> int:
    """Run the trials of each arm and score each final workspace inside Inspect AI.

    The `execute` of an arm runs one user turn and fills the record that it gets. Inspect keeps the sample store when a solver or scorer raises, so a runner error keeps the partial record.
    Inspect runs a trial again only after an error, not after a failed check.
    """
    manifest = load_case((run / "case.toml").read_bytes())
    by_name = {arm.name: arm for arm in arms}

    @solver
    def agent_cli():
        async def solve(state: TaskState, generate: Generate) -> TaskState:
            arm = by_name[str(state.sample_id)]
            execute = arm.execute
            record = TrialRecord(
                arm=arm.name,
                agent_version=agent_version,
                selected_model=choice.model,
                selected_effort=choice.effort,
            )
            start = time.monotonic()
            try:
                trial_dir = await asyncio.to_thread(_new_trial_dir, arm.root, state.epoch)
                record.directory = trial_dir.relative_to(run).as_posix()
                if isinstance(execute, GuestTrial):
                    await _run_in_guest(execute, manifest, record, trial_dir, choice)
                else:
                    await _run_on_host(execute, manifest, record, trial_dir, choice)
            except TimeoutError as error:
                # Inspect treats this type as a sample limit and scores the trial.
                record.error = _describe(error)
                raise RuntimeError(f"The {runner_name} runner timed out") from error
            except Exception as error:
                record.error = _describe(error)
                raise
            finally:
                record.duration_seconds = time.monotonic() - start
                _save(state, record)
            return state

        return solve

    def check_workspace(record: TrialRecord) -> Score:
        if record.directory is None:
            raise RuntimeError("The trial has no directory")
        trial_dir = run / record.directory
        response = trial_dir / "response.txt"
        calls = trial_dir / mocks.CALLS_NAME
        results = checks.run_checks(
            run / "case.toml",
            trial_dir / "workspace",
            response if response.exists() else None,
            calls if calls.exists() else None,
            trial_dir / TURNS_NAME,
        )
        record.checks = results
        record.outcome = Outcome.PASS if all(result.passed for result in results) else Outcome.FAIL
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
            record = _load(state.store.get(RECORD_KEY))
            try:
                return await asyncio.to_thread(check_workspace, record)
            except Exception as error:
                record.error = _describe(error)
                raise
            finally:
                _save(state, record)

        return score

    try:
        logs = eval(
            Task(
                name=case.replace("/", "-"),
                dataset=[
                    Sample(
                        id=arm.name,
                        input=[ChatMessageUser(content=prompt) for prompt in manifest.prompts],
                        sandbox=arm.execute.sandbox if isinstance(arm.execute, GuestTrial) else None,
                    )
                    for arm in arms
                ],
                solver=agent_cli(),
                scorer=workspace_checks(),
                metadata={"case": case, "revision": revision, "runner": runner_name},
            ),
            model="none",
            log_dir=str(run / "logs"),
            log_format="eval",
            display="plain",
            epochs=trials,
            retry_on_error=retries,
            # A trial with an error gets no score, and the other trials continue.
            fail_on_error=False,
            max_samples=MAX_PARALLEL_TRIALS,
            max_sandboxes=MAX_PARALLEL_TRIALS,
        )
    finally:
        GuestEnvironment.destroy_leftovers()
    return _finish(logs, runner_name)
