"""Execute one non-interactive trial using Codex CLI."""

import subprocess
from pathlib import Path

from dotfiles_eval.record import StagedSkill, TrialRecord
from dotfiles_eval.runner.codex_events import read_stream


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
    stream_problem = read_stream(events_path.read_bytes(), skill, record)
    if record.final_response is not None:
        (run_dir / "response.txt").write_text(record.final_response, encoding="utf-8")
    problems = [problem for problem in (stream_problem, process_problem) if problem is not None]
    if problems:
        raise CodexError(". ".join(problems) + ". See codex.jsonl and codex.stderr.")
