"""Execute one non-interactive trial using Codex CLI."""

import subprocess
from pathlib import Path
from typing import Any

from dotfiles_eval.record import StagedSkill, TrialRecord
from dotfiles_eval.runner.cli import finish, run_in_guest
from dotfiles_eval.runner.codex_events import read_stream
from dotfiles_eval.runner.guest import GuestEnvironment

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
    finish(run_dir, "codex", record, lambda data: read_stream(data, skill, record), process_problem)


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
    await run_in_guest(
        guest,
        GUEST_COMMAND,
        prompt,
        name="codex",
        label="codex exec",
        run_dir=run_dir,
        record=record,
        read_stream=lambda data: read_stream(data, skill, record),
        timeout=timeout,
    )
