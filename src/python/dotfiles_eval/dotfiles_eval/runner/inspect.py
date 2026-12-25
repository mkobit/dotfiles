"""Shared Inspect AI task wrapper for skill eval runners."""

import asyncio
import json
import sys
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from inspect_ai import Task, eval
from inspect_ai.dataset import Sample
from inspect_ai.scorer import CORRECT, INCORRECT, Score, Target, accuracy, scorer
from inspect_ai.solver import Generate, TaskState, solver
from inspect_ai.util import SandboxEnvironmentSpec, sandbox

from dotfiles_eval import checks
from dotfiles_eval.record import RECORD_KEY, Outcome, TrialRecord
from dotfiles_eval.runner.guest import GuestEnvironment, GuestError, mocks
from dotfiles_eval.schema import Mock


@dataclass(frozen=True)
class GuestTrial:
    """An agent run in a new guest. `sandbox` selects and configures the guest."""

    sandbox: SandboxEnvironmentSpec
    execute: Callable[[GuestEnvironment[Any], str, TrialRecord], Awaitable[None]]
    mocks: list[Mock] = field(default_factory=list)


def _save(state: TaskState, record: TrialRecord) -> None:
    state.store.set(RECORD_KEY, record.model_dump(mode="json"))


def _load(store: object) -> TrialRecord:
    return TrialRecord.model_validate_json(json.dumps(store))


def _describe(error: Exception) -> str:
    return f"{type(error).__name__}: {error}"


async def _run_in_guest(trial: GuestTrial, prompt: str, record: TrialRecord, workspace: Path) -> None:
    guest = sandbox().as_type(GuestEnvironment)
    record.boundary = guest.boundary
    record.boundary_version = guest.version
    try:
        if trial.mocks:
            await mocks.install(guest, trial.mocks)
        try:
            try:
                await trial.execute(guest, prompt, record)
            finally:
                if trial.mocks:
                    record.mock_calls = await mocks.collect(guest, workspace.parent)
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


def evaluate_task(
    run: Path,
    case: str,
    revision: str,
    *,
    runner_name: str,
    execute: Callable[[str, TrialRecord], None] | GuestTrial,
    agent_version: str | None = None,
) -> int:
    """Run an agent callable and score its final workspace inside Inspect AI.

    A plain `execute` runs on the host. A `GuestTrial` runs in a guest. `execute` fills the record that it gets. Inspect keeps the sample store when a solver or scorer
    raises, so a runner error keeps the partial record.
    """
    workspace = run / "workspace"

    @solver
    def agent_cli():
        async def solve(state: TaskState, generate: Generate) -> TaskState:
            record = TrialRecord(agent_version=agent_version)
            start = time.monotonic()
            try:
                if isinstance(execute, GuestTrial):
                    await _run_in_guest(execute, state.user_prompt.text, record, workspace)
                else:
                    await asyncio.to_thread(execute, state.user_prompt.text, record)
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
        response = run / "response.txt"
        calls = run / mocks.CALLS_NAME
        results = checks.run_checks(
            run / "case.toml",
            workspace,
            response if response.exists() else None,
            calls if calls.exists() else None,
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
                dataset=[Sample(id=case, input=(run / "prompt.txt").read_text(encoding="utf-8"))],
                solver=agent_cli(),
                scorer=workspace_checks(),
                sandbox=execute.sandbox if isinstance(execute, GuestTrial) else None,
                metadata={"revision": revision, "runner": runner_name},
            ),
            model="none",
            log_dir=str(run / "logs"),
            log_format="eval",
            display="plain",
        )
    finally:
        GuestEnvironment.destroy_leftovers()
    samples = (logs[0].samples or []) if logs else []
    if samples and RECORD_KEY in samples[0].store:
        print(_load(samples[0].store[RECORD_KEY]).summary())
    if not logs or logs[0].status != "success":
        if logs and logs[0].error:
            print(logs[0].error.message, file=sys.stderr)
        print(f"Eval runner ({runner_name}) failed. Check the Inspect log and {runner_name}.stderr.", file=sys.stderr)
        return 2
    scores = (samples[0].scores or {}) if samples else {}
    result = scores.get("workspace_checks")
    if result is None or not isinstance(result.value, dict):
        print("Inspect did not record a workspace score.", file=sys.stderr)
        return 2
    return 0 if all(value == CORRECT for value in result.value.values()) else 1
