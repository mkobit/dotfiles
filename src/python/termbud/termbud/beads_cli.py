from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import typer

from termbud.beads import find_beads_root, resolve_bd_cmd, resolve_prefix

app = typer.Typer(help="Beads helpers and viewer commands")


def _pager_cmd() -> list[str] | None:
    raw = os.environ.get("PAGER", "").strip()
    if raw:
        parts = shlex.split(raw)
        if parts and shutil.which(parts[0]) is not None:
            return parts
    if shutil.which("less") is not None:
        return ["less", "-R"]
    return None


@app.command("prefix")
def prefix_cmd(
    cwd: Path | None = typer.Option(
        None,
        "--cwd",
        help="Directory to resolve the Beads repository from (defaults to current directory)",
    ),
) -> None:
    """Print the resolved Beads issue prefix for the repository."""
    prefix = resolve_prefix(cwd=cwd)
    if prefix is None:
        print("termbud: not in a Beads repository or prefix could not be resolved", file=sys.stderr)
        raise typer.Exit(1)
    print(prefix)


@app.command("show")
def show_cmd(
    issue_id: str = typer.Argument(..., help="Beads issue ID to display"),
    watch: bool = typer.Option(
        True,
        "--watch/--no-watch",
        help="Auto-refresh issue details using `bd show --watch`",
    ),
    pager: bool = typer.Option(
        False,
        "--pager/--no-pager",
        help="Pipe static `bd show` output into $PAGER (implies --no-watch)",
    ),
    cwd: Path | None = typer.Option(
        None,
        "--cwd",
        help="Directory to resolve the Beads repository from (defaults to current directory)",
    ),
) -> None:
    """Display a Beads issue using the shared viewer command."""
    root = find_beads_root(cwd=cwd)
    if root is None:
        print("termbud: not in a Beads repository (no .beads directory found)", file=sys.stderr)
        raise typer.Exit(1)

    bd_cmd = resolve_bd_cmd(root)
    if bd_cmd is None:
        print("termbud: bd not found on PATH or via mise", file=sys.stderr)
        raise typer.Exit(1)

    base_cmd = [*bd_cmd, "-C", str(root), "show", f"--id={issue_id}"]

    if pager:
        result = subprocess.run(base_cmd, cwd=root, capture_output=True, text=True, check=False)
        if result.returncode != 0:
            if result.stderr:
                print(result.stderr, file=sys.stderr, end="")
            raise typer.Exit(result.returncode)
        pager_argv = _pager_cmd() if sys.stdout.isatty() else None
        if pager_argv is not None:
            try:
                subprocess.run(pager_argv, input=result.stdout, text=True, check=False)
            except KeyboardInterrupt:
                raise typer.Exit(0) from None
        else:
            print(result.stdout, end="")
        return

    cmd = [*base_cmd, "--watch"] if watch else base_cmd
    try:
        completed = subprocess.run(cmd, cwd=root, check=False)
    except KeyboardInterrupt:
        raise typer.Exit(0) from None
    if completed.returncode != 0:
        raise typer.Exit(completed.returncode)
