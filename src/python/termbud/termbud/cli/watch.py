from __future__ import annotations

import contextlib
import json
import os
import select
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Generator, Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any, NoReturn

import typer
from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

app = typer.Typer(help="Live project watcher panes")

_DEFAULT_PR_INTERVAL = 120
_DEFAULT_PENDING_CI_INTERVAL = 25
_DEFAULT_FULL_SYNC_INTERVAL = 300
_LOCAL_POLL_STEP = 1.0
_GITHUB_API_TIMEOUT = 10.0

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


def _remotes_refs_signature(git_dir: Path | None) -> tuple[tuple[str, int], ...]:
    """Return a sorted snapshot of mtimes for remote-tracking refs and packed-refs."""
    if git_dir is None:
        return ()

    entries: list[tuple[str, int]] = []
    remotes_dir = git_dir / "refs" / "remotes"
    if remotes_dir.is_dir():
        with contextlib.suppress(OSError):
            entries.append(("refs/remotes", remotes_dir.stat().st_mtime_ns))
        for path in remotes_dir.rglob("*"):
            with contextlib.suppress(OSError):
                entries.append((path.relative_to(git_dir).as_posix(), path.stat().st_mtime_ns))

    packed_refs = git_dir / "packed-refs"
    if packed_refs.is_file():
        with contextlib.suppress(OSError):
            entries.append(("packed-refs", packed_refs.stat().st_mtime_ns))

    entries.sort()
    return tuple(entries)


def _drain_fd(fd: int) -> None:
    """Drain all pending bytes from a non-blocking file descriptor."""
    while True:
        try:
            chunk = os.read(fd, 1024)
        except BlockingIOError:
            break
        if not chunk:
            break


@contextlib.contextmanager
def _sigusr1_wake_pipe() -> Generator[int | None]:
    """Register a SIGUSR1 handler backed by a self-pipe for immediate wakeup."""
    if not hasattr(signal, "SIGUSR1") or threading.current_thread() is not threading.main_thread():
        yield None
        return

    r_fd, w_fd = os.pipe()
    os.set_blocking(r_fd, False)
    os.set_blocking(w_fd, False)

    def _handle_sigusr1(_signum: int, _frame: Any) -> None:
        with contextlib.suppress(OSError):
            os.write(w_fd, b"\x01")

    prev_handler = signal.signal(signal.SIGUSR1, _handle_sigusr1)
    try:
        yield r_fd
    finally:
        signal.signal(signal.SIGUSR1, prev_handler)
        os.close(r_fd)
        os.close(w_fd)


def _wait_for_refresh(
    interval: int,
    *,
    wake_fd: int | None = None,
    git_dir: Path | None = None,
    poll_step: float = _LOCAL_POLL_STEP,
) -> str:
    """Wait up to interval seconds, waking early on Enter, SIGUSR1, or git remote ref changes."""
    deadline = time.monotonic() + interval
    baseline_refs = _remotes_refs_signature(git_dir) if git_dir is not None else None
    stdin_tty = sys.stdin.isatty()

    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return "timeout"

        step = min(remaining, poll_step) if git_dir is not None else remaining
        read_fds: list[Any] = []
        if stdin_tty:
            read_fds.append(sys.stdin)
        if wake_fd is not None:
            read_fds.append(wake_fd)

        if read_fds:
            ready, _, _ = select.select(read_fds, [], [], step)
            if wake_fd is not None and wake_fd in ready:
                _drain_fd(wake_fd)
                return "signal"
            if stdin_tty and sys.stdin in ready:
                sys.stdin.readline()
                return "stdin"
        else:
            time.sleep(step)

        if git_dir is not None and _remotes_refs_signature(git_dir) != baseline_refs:
            return "git"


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


def _has_pending_checks(prs: Sequence[Mapping[str, Any]]) -> bool:
    """Return True if any PR has a check currently in a pending state."""
    for pr in prs:
        checks = pr.get("statusCheckRollup") or []
        if any(_check_state(check) in _PENDING_CHECK_STATES for check in checks):
            return True
    return False


def _compute_poll_interval(
    prs: Sequence[Mapping[str, Any]],
    base_interval: int,
    pending_interval: int = _DEFAULT_PENDING_CI_INTERVAL,
) -> int:
    """Return a shorter poll interval while CI checks are pending."""
    if _has_pending_checks(prs):
        return min(base_interval, pending_interval)
    return base_interval


def _git_common_dir(cwd: Path) -> Path | None:
    """Return the shared git directory for cwd (works in linked worktrees)."""
    res = subprocess.run(
        ["git", "rev-parse", "--git-common-dir"],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0 or not res.stdout.strip():
        return None
    raw = Path(res.stdout.strip())
    return raw if raw.is_absolute() else (cwd / raw).resolve()


def _resolve_github_repo(gh_cmd: Sequence[str], cwd: Path) -> tuple[str, str] | None:
    """Resolve (hostname, owner/repo) for the current repository via gh."""
    res = subprocess.run(
        [*gh_cmd, "repo", "view", "--json", "nameWithOwner,url"],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0 or not res.stdout.strip():
        return None
    try:
        payload = json.loads(res.stdout)
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, Mapping):
        return None
    owner_repo = payload.get("nameWithOwner")
    url = payload.get("url")
    if not isinstance(owner_repo, str) or "/" not in owner_repo:
        return None
    hostname = urllib.parse.urlparse(url).hostname if isinstance(url, str) else None
    return (hostname or "github.com", owner_repo)


def _pulls_api_url(hostname: str, owner_repo: str) -> str:
    """Build the GitHub REST API URL for open pull requests."""
    api_base = "https://api.github.com" if hostname == "github.com" else f"https://{hostname}/api/v3"
    return f"{api_base}/repos/{owner_repo}/pulls?state=open&sort=updated&direction=desc&per_page=20"


def _fetch_gh_token(gh_cmd: Sequence[str], cwd: Path, hostname: str) -> str | None:
    """Fetch an auth token from gh for the given GitHub hostname."""
    res = subprocess.run(
        [*gh_cmd, "auth", "token", "--hostname", hostname],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0:
        return None
    token = res.stdout.strip()
    return token or None


class _PrEtagGate:
    """Conditional ETag gate for open pull requests using stdlib urllib."""

    def __init__(
        self,
        api_url: str,
        token_fetcher: Callable[[], str | None],
        *,
        opener: Callable[..., Any] | None = None,
        timeout: float = _GITHUB_API_TIMEOUT,
    ) -> None:
        if not api_url.startswith("https://"):
            msg = f"Refusing non-HTTPS GitHub API URL: {api_url}"
            raise ValueError(msg)
        self._api_url = api_url
        self._token_fetcher = token_fetcher
        self._opener = opener
        self._timeout = timeout
        self._token: str | None = None
        self._etag: str | None = None

    def _get_token(self, *, force_refresh: bool = False) -> str | None:
        if self._token is None or force_refresh:
            self._token = self._token_fetcher()
        return self._token

    def _request(self, *, use_etag: bool, retry_auth: bool = True) -> bool:
        token = self._get_token()
        if token is None or not token:
            return True

        headers: dict[str, str] = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "termbud-watch-prs",
            "Authorization": f"Bearer {token}",
        }
        if use_etag and self._etag is not None:
            headers["If-None-Match"] = self._etag

        req = urllib.request.Request(self._api_url, headers=headers, method="GET")  # noqa: S310
        opener = self._opener if self._opener is not None else urllib.request.urlopen
        try:
            with opener(req, timeout=self._timeout) as resp:
                etag = resp.headers.get("ETag")
                if etag is not None and etag:
                    self._etag = etag
                return True
        except urllib.error.HTTPError as err:
            if err.code == 304:
                etag = err.headers.get("ETag")
                if etag is not None and etag:
                    self._etag = etag
                return False
            if err.code == 401 and retry_auth and self._get_token(force_refresh=True) is not None:
                return self._request(use_etag=use_etag, retry_auth=False)
            return True
        except urllib.error.URLError, OSError:
            return True

    def prime(self) -> None:
        """Best-effort fetch to populate the initial ETag before a full refresh."""
        self._request(use_etag=False)

    def check_modified(self) -> bool:
        """Return False on 304 Not Modified, True when changed or on fallback."""
        return self._request(use_etag=True)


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
    effective_interval = (
        interval if interval is not None else int(os.environ.get("GH_PR_WATCH_INTERVAL", str(_DEFAULT_PR_INTERVAL)))
    )
    full_sync_interval = max(effective_interval, _DEFAULT_FULL_SYNC_INTERVAL)

    gh_cmd = _resolve_tool_cmd("gh", cwd)
    if gh_cmd is None:
        _exec_shell(console, "gh not found on PATH or mise; opening shell.")
    if not _has_github_remote(cwd):
        _exec_shell(console, "No GitHub remote detected; opening shell.")

    repo_info = _resolve_github_repo(gh_cmd, cwd)
    etag_gate: _PrEtagGate | None = None
    if repo_info is not None:
        hostname, owner_repo = repo_info
        etag_gate = _PrEtagGate(
            _pulls_api_url(hostname, owner_repo),
            lambda: _fetch_gh_token(gh_cmd, cwd, hostname),
        )
    git_dir = _git_common_dir(cwd)

    last_prs: list[Mapping[str, Any]] = []
    last_full_sync: float | None = None
    trigger = "startup"

    try:
        with _sigusr1_wake_pipe() as wake_fd:
            while True:
                now_mono = time.monotonic()
                has_pending = _has_pending_checks(last_prs)
                full_sync_due = last_full_sync is None or (now_mono - last_full_sync) >= full_sync_interval
                force_refresh = trigger != "timeout" or has_pending or full_sync_due or etag_gate is None

                if force_refresh:
                    if etag_gate is not None and not has_pending:
                        etag_gate.prime()
                    should_fetch = True
                else:
                    should_fetch = etag_gate.check_modified()

                if should_fetch:
                    result = subprocess.run(
                        [*gh_cmd, "pr", "list", "--state", "open", "--limit", "20", "--json", _PR_FIELDS],
                        cwd=cwd,
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    now_str = datetime.now().strftime("%H:%M:%S")
                    console.clear()
                    if result.returncode != 0:
                        detail = result.stderr.strip() or result.stdout.strip() or f"gh exited with {result.returncode}"
                        console.print(Panel(detail, title=f"GitHub PRs ({now_str})", border_style="red"))
                        next_interval = effective_interval
                    else:
                        try:
                            prs = json.loads(result.stdout)
                            last_prs = prs if isinstance(prs, list) else []
                            last_full_sync = now_mono
                            next_interval = _compute_poll_interval(last_prs, effective_interval)
                            console.print(build_prs_table(last_prs, now_str, next_interval))
                        except json.JSONDecodeError as err:
                            console.print(
                                Panel(
                                    f"Invalid JSON from gh: {err}",
                                    title=f"GitHub PRs ({now_str})",
                                    border_style="red",
                                )
                            )
                            next_interval = effective_interval
                else:
                    next_interval = _compute_poll_interval(last_prs, effective_interval)

                trigger = _wait_for_refresh(next_interval, wake_fd=wake_fd, git_dir=git_dir)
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
