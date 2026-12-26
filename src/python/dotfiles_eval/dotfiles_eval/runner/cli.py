"""Run an agent CLI in a guest and turn its event stream into a trial record."""

from collections.abc import Callable
from pathlib import Path
from typing import Any

from dotfiles_eval.record import TurnRecord
from dotfiles_eval.runner.guest import GUEST_WORKSPACE, GuestEnvironment
from dotfiles_eval.runner.turn import Turn

# Fills the record from the event stream. Returns why the stream is not a complete trial, if it is not.
type ReadStream = Callable[[bytes], str | None]


class AgentError(RuntimeError):
    """The agent process or its event stream cannot show a complete trial."""


async def run_in_guest(
    guest: GuestEnvironment[Any],
    command: list[str],
    turn: Turn,
    *,
    name: str,
    label: str,
    record: TurnRecord,
    read_stream: ReadStream,
    env: dict[str, str] | None = None,
    timeout: int = 600,
) -> None:
    """Send the prompt to the command and save its output as `<name>.jsonl` and `<name>.stderr`."""
    name = turn.log_name(name)
    run_dir = turn.trial_dir
    process_problem = None
    try:
        done = await guest.command(
            [*guest.agent_prefix, *command],
            cwd=GUEST_WORKSPACE,
            env=env,
            stdin=turn.prompt.encode(),
            stdout=run_dir / f"{name}.jsonl",
            stderr=run_dir / f"{name}.stderr",
            timeout=timeout,
        )
    except TimeoutError:
        process_problem = f"{label} did not finish in {timeout} seconds"
    else:
        if done.code != 0:
            process_problem = f"{label} exited with status {done.code}"
    finish(run_dir, name, record, read_stream, process_problem)


def finish(run_dir: Path, name: str, record: TurnRecord, read_stream: ReadStream, process_problem: str | None) -> None:
    """Fill the record, save the final response, and raise if the trial is not complete."""
    try:
        stream_problem = read_stream((run_dir / f"{name}.jsonl").read_bytes())
    finally:
        if record.final_response is not None:
            (run_dir / "response.txt").write_text(record.final_response, encoding="utf-8")
    problems = [problem for problem in (stream_problem, process_problem) if problem is not None]
    if problems:
        raise AgentError(". ".join(problems) + f". See {name}.jsonl and {name}.stderr.")
