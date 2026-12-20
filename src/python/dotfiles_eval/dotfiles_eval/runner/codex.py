"""Execute one non-interactive trial using Codex CLI."""

import subprocess
from pathlib import Path


def run_codex(prompt: str, *, run_dir: Path, workspace: Path, env: dict[str, str], timeout: int = 600) -> None:
    """Run `codex exec`, save NDJSON events and stderr."""
    with (run_dir / "codex.jsonl").open("wb") as events, (run_dir / "codex.stderr").open("wb") as stderr:
        subprocess.run(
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
            check=True,
        )
