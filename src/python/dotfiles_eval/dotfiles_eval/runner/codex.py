"""Execute one non-interactive trial using Codex CLI."""

import subprocess
from pathlib import Path
from typing import Any

from dotfiles_eval.record import StagedSkill, TrialRecord
from dotfiles_eval.runner.cli import ReadStream, finish, run_in_guest
from dotfiles_eval.runner.codex_events import read_stream
from dotfiles_eval.runner.guest import GuestEnvironment
from dotfiles_eval.runner.turn import Turn

# The guest is the boundary, so only there can Codex run without its own sandbox and approvals.
GUEST_COMMAND = [
    "codex",
    "exec",
    "--json",
    "--skip-git-repo-check",
    "--dangerously-bypass-approvals-and-sandbox",
    "-c",
    'web_search="disabled"',
]


def _session(turn: Turn) -> list[str]:
    """The last arguments of `codex exec`. The prompt comes from standard input."""
    keep = [] if turn.keep_session else ["--ephemeral"]
    resume = [] if turn.session_id is None else ["resume", turn.session_id]
    return [*keep, *resume, "-"]


def _reader(turn: Turn, skill: StagedSkill, record: TrialRecord) -> ReadStream:
    def read(data: bytes) -> str | None:
        problem = read_stream(data, skill, record)
        turn.remove_earlier_tokens(record)
        return problem

    return read


def run_codex(
    turn: Turn,
    *,
    run_dir: Path,
    workspace: Path,
    env: dict[str, str],
    skill: StagedSkill,
    record: TrialRecord,
    timeout: int = 600,
) -> None:
    """Run `codex exec`, save NDJSON events and stderr, and fill the trial record.

    The record gets what the stream shows even if this raises.
    """
    name = turn.log_name("codex")
    process_problem = None
    with (run_dir / f"{name}.jsonl").open("wb") as events, (run_dir / f"{name}.stderr").open("wb") as stderr:
        try:
            code = subprocess.run(
                [
                    "codex",
                    "-a",
                    "never",
                    "exec",
                    "--json",
                    "--sandbox",
                    "workspace-write",
                    "--skip-git-repo-check",
                    "-c",
                    "sandbox_workspace_write.network_access=false",
                    "-c",
                    'web_search="disabled"',
                    *_session(turn),
                ],
                cwd=workspace,
                env=env,
                input=turn.prompt.encode(),
                stdout=events,
                stderr=stderr,
                timeout=timeout,
                check=False,
            ).returncode
        except subprocess.TimeoutExpired:
            process_problem = f"codex exec did not finish in {timeout} seconds"
        else:
            if code != 0:
                process_problem = f"codex exec exited with status {code}"
    finish(run_dir, name, record, _reader(turn, skill, record), process_problem)


async def run_codex_in_guest(
    guest: GuestEnvironment[Any],
    turn: Turn,
    *,
    run_dir: Path,
    skill: StagedSkill,
    record: TrialRecord,
    timeout: int = 600,
) -> None:
    """Run `codex exec` in a guest with the same outputs as `run_codex`."""
    record.agent_version = (await guest.output(["codex", "--version"])).removeprefix("codex-cli ")
    await run_in_guest(
        guest,
        [*GUEST_COMMAND, *_session(turn)],
        turn,
        name="codex",
        label="codex exec",
        run_dir=run_dir,
        record=record,
        read_stream=_reader(turn, skill, record),
        timeout=timeout,
    )
