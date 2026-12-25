from __future__ import annotations

import json
import os
import select
import shutil
import subprocess
import sys
import time
from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any, NoReturn

import typer
from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

app = typer.Typer(help="Live project watcher panes")

_FAILED_CHECK_STATES = frozenset(
    {
        "FAILURE",
        "ERROR",
        "TIMED_OUT",
        "CANCELLED",
        "ACTION_REQUIRED",
        "STARTUP_FAILURE",
    }
)
_PENDING_CHECK_STATES = frozenset(
    {
        "PENDING",
        "IN_PROGRESS",
        "QUEUED",
        "EXPECTED",
        "WAITING",
        "REQUESTED",
    }
)
_REVIEW_BADGES: dict[str, str] = {
    "APPROVED": "[green]✓[/green]",
    "CHANGES_REQUESTED": "[red]✗[/red]",
    "REVIEW_REQUIRED": "[yellow]?[/yellow]",
}
_PRIORITY_STYLES: dict[int, str] = {
    0: "bold red",
    1: "bold yellow",
    2: "cyan",
}
_PR_FIELDS = "number,title,headRefName,isDraft,reviewDecision,statusCheckRollup,mergeStateStatus,author"


def _resolve_tool_cmd(tool: str, cwd: Path) -> list[str] | None:
    """Resolve a CLI tool directly from PATH or via mise."""
    if shutil.which(tool) is not None:
        return [tool]

    mise_path = shutil.which("mise")
    if mise_path is None:
        candidate = Path.home() / ".local" / "bin" / "mise"
        if candidate.is_file() and os.access(candidate, os.X_OK):
            mise_path = str(candidate)

    if mise_path is None:
        return None

    probe = subprocess.run(
        [mise_path, "which", tool],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )
    if probe.returncode == 0:
        return [mise_path, "exec", "--", tool]
    return None


def _exec_shell(console: Console, message: str) -> NoReturn:
    """Print a status message and replace the process with an interactive shell."""
    console.print(f"[dim]{message}[/dim]")
    shell = os.environ.get("SHELL") or "bash"
    os.execvp(shell, [shell])  # noqa: S606


def _wait_for_refresh(interval: int) -> None:
    """Sleep for interval seconds, waking early if the user presses Enter on a TTY."""
    if sys.stdin.isatty():
        ready, _, _ = select.select([sys.stdin], [], [], interval)
        if ready:
            sys.stdin.readline()
    else:
        time.sleep(interval)


def _check_state(check: Mapping[str, Any]) -> str:
    """Extract normalized upper-case state from a GitHub statusCheckRollup item."""
    for key in ("conclusion", "state", "status"):
        val = check.get(key)
        if isinstance(val, str) and val:
            return val.upper()
    return ""


def _summarize_checks(checks: Sequence[Mapping[str, Any]]) -> str:
    """Render a compact Rich badge summarizing PR check states."""
    if not checks:
        return "[dim]-[/dim]"

    states = [_check_state(c) for c in checks]
    failed = sum(1 for s in states if s in _FAILED_CHECK_STATES)
    if failed:
        suffix = str(failed) if failed > 1 else ""
        return f"[bold red]✗{suffix}[/bold red]"

    if any(s in _PENDING_CHECK_STATES for s in states):
        return "[bold yellow]●[/bold yellow]"

    return "[bold green]✓[/bold green]"


def _summarize_review(decision: Any) -> str:
    """Render a compact Rich badge for PR reviewDecision."""
    if isinstance(decision, str):
        return _REVIEW_BADGES.get(decision.upper(), "[dim]-[/dim]")
    return "[dim]-[/dim]"


def build_prs_table(prs: Sequence[Mapping[str, Any]], updated_at: str, interval: int) -> Table:
    """Build a Rich table displaying open GitHub pull requests."""
    table = Table(
        title=f"GitHub PRs ({updated_at}) · {interval}s · Enter to refresh",
        box=box.SIMPLE_HEAVY,
        expand=True,
    )
    table.add_column("#", style="cyan bold", no_wrap=True)
    table.add_column("Title", overflow="ellipsis")
    table.add_column("Checks", no_wrap=True)
    table.add_column("Review", no_wrap=True)

    if not prs:
        table.add_row("", "[dim]No open pull requests[/dim]", "", "")
        return table

    for pr in prs:
        number = f"#{pr.get('number', '?')}"
        title = str(pr.get("title") or "")
        is_draft = bool(pr.get("isDraft"))
        if is_draft:
            number = f"[dim]{number}[/dim]"
            title = f"[dim]\\[draft][/dim] {title}"
        checks = pr.get("statusCheckRollup") or []
        table.add_row(
            number,
            title,
            _summarize_checks(checks),
            _summarize_review(pr.get("reviewDecision")),
        )
    return table


def _format_priority(priority: Any) -> str:
    """Format a Beads issue priority with Rich styling."""
    if isinstance(priority, int):
        style = _PRIORITY_STYLES.get(priority, "dim")
        return f"[{style}]P{priority}[/{style}]"
    return "[dim]-[/dim]"


def build_beads_table(issues: Sequence[Mapping[str, Any]], updated_at: str, interval: int) -> Table:
    """Build a Rich table displaying ready Beads issues."""
    table = Table(
        title=f"Beads ready ({updated_at}) · {interval}s · Enter to refresh",
        box=box.SIMPLE_HEAVY,
        expand=True,
    )
    table.add_column("P", no_wrap=True)
    table.add_column("ID", style="bold", no_wrap=True)
    table.add_column("Title", overflow="ellipsis")
    table.add_column("Type", style="dim", no_wrap=True)

    if not issues:
        table.add_row("", "", "[dim]No ready issues[/dim]", "")
        return table

    for issue in issues:
        table.add_row(
            _format_priority(issue.get("priority")),
            str(issue.get("id") or ""),
            str(issue.get("title") or ""),
            str(issue.get("issue_type") or issue.get("type") or ""),
        )
    return table


def _git_top_level(cwd: Path) -> Path:
    """Return the git repository root for cwd, or cwd if not in a git repo."""
    res = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode == 0 and res.stdout.strip():
        return Path(res.stdout.strip())
    return cwd


def _has_github_remote(cwd: Path) -> bool:
    """Return True if cwd is a git work tree with a GitHub remote."""
    inside = subprocess.run(
        ["git", "rev-parse", "--is-inside-work-tree"],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )
    if inside.returncode != 0:
        return False

    remotes = subprocess.run(
        ["git", "remote", "-v"],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )
    return "github" in remotes.stdout.lower()


@app.command("prs")
def watch_prs(
    interval: int | None = typer.Option(
        None,
        "--interval",
        "-i",
        help="Refresh interval in seconds (default: $GH_PR_WATCH_INTERVAL or 120)",
    ),
) -> None:
    """Watch open GitHub pull requests in a Rich table."""
    console = Console()
    cwd = Path.cwd()
    effective_interval = interval if interval is not None else int(os.environ.get("GH_PR_WATCH_INTERVAL", "120"))

    gh_cmd = _resolve_tool_cmd("gh", cwd)
    if gh_cmd is None:
        _exec_shell(console, "gh not found on PATH or mise; opening shell.")
    if not _has_github_remote(cwd):
        _exec_shell(console, "No GitHub remote detected; opening shell.")

    try:
        while True:
            result = subprocess.run(
                [*gh_cmd, "pr", "list", "--state", "open", "--limit", "20", "--json", _PR_FIELDS],
                cwd=cwd,
                capture_output=True,
                text=True,
                check=False,
            )
            now = datetime.now().strftime("%H:%M:%S")
            console.clear()
            if result.returncode != 0:
                detail = result.stderr.strip() or result.stdout.strip() or f"gh exited with {result.returncode}"
                console.print(Panel(detail, title=f"GitHub PRs ({now})", border_style="red"))
            else:
                try:
                    prs = json.loads(result.stdout)
                    console.print(build_prs_table(prs, now, effective_interval))
                except json.JSONDecodeError as err:
                    console.print(
                        Panel(f"Invalid JSON from gh: {err}", title=f"GitHub PRs ({now})", border_style="red")
                    )
            _wait_for_refresh(effective_interval)
    except KeyboardInterrupt:
        raise typer.Exit(0) from None


@app.command("beads")
def watch_beads(
    interval: int | None = typer.Option(
        None,
        "--interval",
        "-i",
        help="Refresh interval in seconds (default: $BEADS_WATCH_INTERVAL or 30)",
    ),
) -> None:
    """Watch ready Beads issues in a Rich table."""
    console = Console()
    cwd = Path.cwd()
    effective_interval = interval if interval is not None else int(os.environ.get("BEADS_WATCH_INTERVAL", "30"))

    bd_cmd = _resolve_tool_cmd("bd", cwd)
    if bd_cmd is None:
        _exec_shell(console, "bd not found on PATH or mise; opening shell.")

    repo_root = _git_top_level(cwd)
    if not (repo_root / ".beads").is_dir():
        _exec_shell(console, f"No .beads directory in {repo_root}; opening shell.")

    try:
        while True:
            result = subprocess.run(
                [*bd_cmd, "ready", "--json"],
                cwd=cwd,
                capture_output=True,
                text=True,
                check=False,
            )
            now = datetime.now().strftime("%H:%M:%S")
            console.clear()
            rendered = False
            if result.returncode == 0:
                try:
                    issues = json.loads(result.stdout)
                    if isinstance(issues, list):
                        console.print(build_beads_table(issues, now, effective_interval))
                        rendered = True
                except json.JSONDecodeError:
                    pass

            if not rendered:
                fallback = subprocess.run(
                    [*bd_cmd, "ready"],
                    cwd=cwd,
                    capture_output=True,
                    text=True,
                    check=False,
                )
                body = fallback.stdout.strip() or fallback.stderr.strip() or "No output"
                border = "cyan" if fallback.returncode == 0 else "red"
                console.print(Panel(body, title=f"Beads ready ({now}) · {effective_interval}s", border_style=border))

            _wait_for_refresh(effective_interval)
    except KeyboardInterrupt:
        raise typer.Exit(0) from None
