"""Execute one non-interactive trial using Antigravity CLI."""

import shutil
import subprocess
import tempfile
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from dotfiles_eval.runner.agy.config import Config
from dotfiles_eval.runner.agy.events import DeniedAction, ResultPayload, extract_result, parse_stream
from dotfiles_eval.runner.agy.quota import TokenUsage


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
    prompt: str,
    *,
    run_dir: Path,
    workspace: Path,
    env: dict[str, str],
    config: Config | None = None,
    timeout: int = 600,
) -> ExecutionSummary:
    """Run `agy --print` from a temp cwd outside the repo, saving events, stderr, and response text."""
    effective = config or Config()
    command = ["agy", *effective.to_args(), "--print", prompt]
    events_path = run_dir / "agy.jsonl"
    stderr_path = run_dir / "agy.stderr"
    # Stage outside the repo so `agy` does not walk up and load the repo's AGENTS.md.
    isolated_root = Path(tempfile.mkdtemp(prefix="dotfiles-eval-ws."))
    isolated_workspace = isolated_root / "workspace"
    try:
        shutil.copytree(workspace, isolated_workspace, symlinks=True)
        with events_path.open("wb") as events_file, stderr_path.open("wb") as stderr_file:
            subprocess.run(
                command,
                cwd=isolated_workspace,
                env=env,
                stdout=events_file,
                stderr=stderr_file,
                timeout=timeout,
                check=True,
            )
    finally:
        if isolated_workspace.exists():
            shutil.rmtree(workspace, ignore_errors=True)
            shutil.copytree(isolated_workspace, workspace, symlinks=True)
        shutil.rmtree(isolated_root, ignore_errors=True)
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
