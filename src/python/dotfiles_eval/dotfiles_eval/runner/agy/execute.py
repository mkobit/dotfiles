"""Execute one non-interactive trial using Antigravity CLI."""

import shutil
import subprocess
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from dotfiles_eval.runner.agy.config import Config
from dotfiles_eval.runner.agy.events import DeniedAction, ResultPayload, extract_result, parse_stream
from dotfiles_eval.runner.agy.quota import TokenUsage
from dotfiles_eval.runner.host import run_agent
from dotfiles_eval.runner.turn import Turn


class ExecutionSummary(BaseModel):
    """Structured summary extracted from an `agy` trial run."""

    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    conversation_id: str | None = None
    status: str | None = None
    duration_seconds: float | None = None
    num_turns: int | None = None
    usage: TokenUsage | None = None
    denied_actions: list[DeniedAction] = []


def run_agy(
    turn: Turn,
    *,
    isolated_root: Path,
    env: dict[str, str],
    config: Config | None = None,
    timeout: int = 600,
) -> ExecutionSummary:
    """Run `agy --print` in `isolated_root`, saving events, stderr, and response text.

    Put `isolated_root` outside the repo, so that `agy` does not walk up and load the repo's AGENTS.md.
    Use the same one for all turns, because a resumed conversation keeps its paths.
    """
    run_dir, workspace = turn.trial_dir, turn.workspace
    effective = config or Config()
    resume = [] if turn.session_id is None else ["--conversation", turn.session_id]
    command = ["agy", *effective.to_args(), *resume, "--print", turn.prompt]
    name = turn.log_name("agy")
    events_path = run_dir / f"{name}.jsonl"
    stderr_path = run_dir / f"{name}.stderr"
    isolated_workspace = isolated_root / "workspace"
    try:
        shutil.copytree(workspace, isolated_workspace, symlinks=True)
        with events_path.open("wb") as events_file, stderr_path.open("wb") as stderr_file:
            code = run_agent(
                command,
                cwd=isolated_workspace,
                env=env,
                stdout=events_file,
                stderr=stderr_file,
                timeout=timeout,
            )
        if code:
            raise subprocess.CalledProcessError(code, command)
    finally:
        if isolated_workspace.exists():
            shutil.rmtree(workspace, ignore_errors=True)
            shutil.copytree(isolated_workspace, workspace, symlinks=True)
            shutil.rmtree(isolated_workspace)
    events = parse_stream(events_path.read_text(encoding="utf-8"))
    result: ResultPayload | None = extract_result(events)
    if result is None:
        return ExecutionSummary()
    (run_dir / "response.txt").write_text(result.response, encoding="utf-8")
    return ExecutionSummary(
        conversation_id=result.conversation_id,
        status=result.status,
        duration_seconds=result.duration_seconds,
        num_turns=result.num_turns,
        usage=result.usage,
        denied_actions=result.denied_actions,
    )
