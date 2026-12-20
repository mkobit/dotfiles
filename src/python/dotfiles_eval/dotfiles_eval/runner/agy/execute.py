"""Execute one non-interactive trial using Antigravity CLI."""

import subprocess
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from dotfiles_eval.runner.agy.config import Config
from dotfiles_eval.runner.agy.events import ResultPayload, extract_result, parse_stream
from dotfiles_eval.runner.agy.quota import TokenUsage


class ExecutionSummary(BaseModel):
    """Structured summary extracted from an `agy` trial run."""

    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    conversation_id: str | None = None
    status: str | None = None
    duration_seconds: float | None = None
    num_turns: int | None = None
    usage: TokenUsage | None = None


def run_agy(
    prompt: str,
    *,
    run_dir: Path,
    workspace: Path,
    env: dict[str, str],
    config: Config | None = None,
    timeout: int = 600,
) -> ExecutionSummary:
    """Run `agy --print`, save NDJSON events, stderr, and final response text."""
    effective = config or Config()
    command = ["agy", *effective.to_args(), "--print", prompt]
    events_path = run_dir / "agy.jsonl"
    stderr_path = run_dir / "agy.stderr"
    with events_path.open("wb") as events_file, stderr_path.open("wb") as stderr_file:
        subprocess.run(
            command,
            cwd=workspace,
            env=env,
            stdout=events_file,
            stderr=stderr_file,
            timeout=timeout,
            check=True,
        )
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
    )
