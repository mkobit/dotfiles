"""Execute one non-interactive trial using Codex CLI."""

import json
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


# The event stream does not name the model, but the session file does.
READ_SESSION = 'cat "${CODEX_HOME:-$HOME/.codex}"/sessions/*/*/*/rollout-*-"$1".jsonl'


def _session(turn: Turn) -> list[str]:
    """The last arguments of `codex exec`. The prompt comes from standard input."""
    choice = turn.choice
    model = [] if choice.model is None else ["--model", choice.model]
    # Codex 0.179 has no `--effort`. Later versions accept this setting too.
    effort = [] if choice.effort is None else ["-c", f'model_reasoning_effort="{choice.effort.value}"']
    resume = [] if turn.session_id is None else ["resume", turn.session_id]
    return [*model, *effort, *resume, "-"]


def _models(session: str) -> list[str] | None:
    """Return the model of the last turn in a session file, or `None` if the file does not show it."""
    model = None
    for line in session.splitlines():
        try:
            entry = json.loads(line)
            if entry["type"] == "turn_context":
                model = entry["payload"]["model"]
        except ValueError, KeyError, TypeError:
            continue
    return [model] if isinstance(model, str) else None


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
    for path in Path(env["CODEX_HOME"], "sessions").rglob("rollout-*.jsonl"):
        if path.stem.endswith(f"-{record.session_id}"):
            record.models = _models(path.read_text(encoding="utf-8"))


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
    if record.session_id is not None:
        session = await guest.command(["sh", "-c", READ_SESSION, "sh", record.session_id], login_shell=False)
        record.models = _models(session.stdout.decode(errors="replace"))
