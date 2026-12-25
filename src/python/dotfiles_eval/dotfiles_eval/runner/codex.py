"""Execute one non-interactive trial using Codex CLI."""

import subprocess
from pathlib import Path
from typing import Any

from dotfiles_eval.record import StagedSkill, TrialRecord
from dotfiles_eval.runner.codex_events import read_stream
from dotfiles_eval.runner.guest import GUEST_WORKSPACE, GuestEnvironment

# The guest is the boundary, so only there can Codex run without its own sandbox and approvals.
GUEST_COMMAND = [
    "codex",
    "exec",
    "--json",
    "--ephemeral",
    "--skip-git-repo-check",
    "--dangerously-bypass-approvals-and-sandbox",
    "-c",
    'web_search="disabled"',
    "-",
]


class CodexError(RuntimeError):
    """The Codex process or its event stream cannot show a complete trial."""


def run_codex(
    prompt: str,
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
    events_path = run_dir / "codex.jsonl"
    process_problem = None
    with events_path.open("wb") as events, (run_dir / "codex.stderr").open("wb") as stderr:
        try:
            code = subprocess.run(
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
                timeout=timeout,
                check=False,
            ).returncode
        except subprocess.TimeoutExpired:
            process_problem = f"codex exec did not finish in {timeout} seconds"
        else:
            if code != 0:
                process_problem = f"codex exec exited with status {code}"
    _finish(run_dir, skill, record, process_problem)


async def run_codex_in_guest(
    guest: GuestEnvironment[Any],
    prompt: str,
    *,
    run_dir: Path,
    skill: StagedSkill,
    record: TrialRecord,
    timeout: int = 600,
) -> None:
    """Run `codex exec` in a guest with the same outputs as `run_codex`."""
    record.agent_version = (await guest.output(["codex", "--version"])).removeprefix("codex-cli ")
    process_problem = None
    try:
        done = await guest.command(
            GUEST_COMMAND,
            cwd=GUEST_WORKSPACE,
            stdin=prompt.encode(),
            stdout=run_dir / "codex.jsonl",
            stderr=run_dir / "codex.stderr",
            timeout=timeout,
        )
    except TimeoutError:
        process_problem = f"codex exec did not finish in {timeout} seconds"
    else:
        if done.code != 0:
            process_problem = f"codex exec exited with status {done.code}"
    _finish(run_dir, skill, record, process_problem)


def _finish(run_dir: Path, skill: StagedSkill, record: TrialRecord, process_problem: str | None) -> None:
    events_path = run_dir / "codex.jsonl"
    stream_problem = read_stream(events_path.read_bytes(), skill, record)
    if record.final_response is not None:
        (run_dir / "response.txt").write_text(record.final_response, encoding="utf-8")
    problems = [problem for problem in (stream_problem, process_problem) if problem is not None]
    if problems:
        raise CodexError(". ".join(problems) + ". See codex.jsonl and codex.stderr.")
