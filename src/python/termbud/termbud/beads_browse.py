from __future__ import annotations

import atexit
import contextlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from termbud.beads import find_beads_root, get_project_id, resolve_bd_cmd
from termbud.beads_hook import (
    active_owners,
    load_mentions,
    register_owner,
    send_fzf_action,
)
from termbud.zellij import _platform_cmds, _zellij

SCOPES: tuple[str, ...] = ("session", "repo", "ready")
_DIM = "\033[2m"
_CYAN = "\033[36m"
_RESET = "\033[0m"


def format_relative_age(ts: float, *, now: float | None = None) -> str:
    """Format an epoch timestamp as a compact relative age (e.g. `12s`, `4m`, `2h`)."""
    current = now if now is not None else time.time()
    delta = max(0, int(current - ts))
    if delta < 60:
        return f"{delta}s"
    if delta < 3600:
        return f"{delta // 60}m"
    if delta < 86400:
        return f"{delta // 3600}h"
    return f"{delta // 86400}d"


def read_scope(scope_file: Path | None, default: str = "session") -> str:
    """Read the current browse scope from `scope_file`, falling back to `default`."""
    if scope_file is not None:
        try:
            val = scope_file.read_text(encoding="utf-8").strip()
            if val in SCOPES:
                return val
        except OSError:
            pass
    return default if default in SCOPES else "session"


def cycle_scope(scope_file: Path, current_default: str = "session") -> str:
    """Advance and persist the browse scope in `scope_file`."""
    current = read_scope(scope_file, default=current_default)
    idx = SCOPES.index(current)
    nxt = SCOPES[(idx + 1) % len(SCOPES)]
    with contextlib.suppress(OSError):
        scope_file.parent.mkdir(parents=True, exist_ok=True)
        scope_file.write_text(nxt + "\n", encoding="utf-8")
    return nxt


def _batch_enrich_short(root: Path, bd_cmd: Sequence[str], issue_ids: Sequence[str]) -> dict[str, str]:
    """Run a single `bd show --short` batch call and map valid IDs to their summary line."""
    if not issue_ids:
        return {}
    res = subprocess.run(
        [*bd_cmd, "-C", str(root), "show", "--short", *issue_ids],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    valid_set = set(issue_ids)
    enriched: dict[str, str] = {}
    for line in res.stdout.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith(("Issue ", "Hint:")):
            continue
        tokens = stripped.split()
        matched_id = next((tok for tok in tokens[:2] if tok in valid_set), None)
        if matched_id is not None:
            enriched[matched_id] = stripped
    return enriched


def _format_ready_lines(root: Path, bd_cmd: Sequence[str]) -> list[str]:
    res = subprocess.run(
        [*bd_cmd, "-C", str(root), "ready", "--json"],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0:
        return []
    try:
        issues = json.loads(res.stdout)
    except json.JSONDecodeError:
        return []
    if not isinstance(issues, list):
        return []

    lines: list[str] = []
    for issue in issues:
        if not isinstance(issue, dict):
            continue
        issue_id = issue.get("id")
        if not isinstance(issue_id, str) or not issue_id:
            continue
        priority = issue.get("priority")
        prio_str = f"P{priority}" if isinstance(priority, int) else "-"
        title = str(issue.get("title") or "")
        lines.append(f"{issue_id}\t{_CYAN}{issue_id}{_RESET} {prio_str} {title}")
    return lines


def render_browse_lines(
    root: Path,
    *,
    scope: str = "session",
    session_name: str | None = None,
    base_state_dir: Path | None = None,
    now: float | None = None,
) -> list[str]:
    r"""Render tab-delimited `fzf` lines (`<id>\t<display>`) for the given scope."""
    bd_cmd = resolve_bd_cmd(root)
    if bd_cmd is None:
        return []

    if scope == "ready":
        return _format_ready_lines(root, bd_cmd)

    project_id = get_project_id(root)
    effective_session = session_name if scope == "session" else None
    mentions: list[dict[str, Any]] = load_mentions(
        project_id,
        session_name=effective_session,
        base_state_dir=base_state_dir,
    )
    if scope == "session" and not mentions:
        # Fall back to repo-wide mentions if the current session has none yet.
        mentions = load_mentions(project_id, session_name=None, base_state_dir=base_state_dir)

    if not mentions:
        return []

    ids = [str(m["id"]) for m in mentions]
    enriched = _batch_enrich_short(root, bd_cmd, ids)
    lines: list[str] = []
    for rec in mentions:
        issue_id = str(rec["id"])
        summary = enriched.get(issue_id)
        if summary is None:
            # Prune regex false positives that do not exist in Beads.
            continue
        ts = rec.get("ts")
        age = format_relative_age(float(ts), now=now) if isinstance(ts, (int, float)) else ""
        agent = str(rec.get("agent") or "")
        badge_parts = [part for part in (age, agent) if part]
        badge = f" {_DIM}[{' '.join(badge_parts)}]{_RESET}" if badge_parts else ""
        lines.append(f"{issue_id}\t{summary}{badge}")
    return lines


def _start_owner_watchdog(
    sock: Path,
    stop_event: threading.Event,
    *,
    poll_interval: float = 2.0,
) -> threading.Thread:
    def _watch() -> None:
        while not stop_event.wait(poll_interval):
            if not active_owners(sock):
                send_fzf_action(sock, "abort")
                return

    thread = threading.Thread(target=_watch, name="beads-owner-watchdog", daemon=True)
    thread.start()
    return thread


def _resolve_termbud_bin() -> str:
    candidate = Path.home() / ".local" / "bin" / "dotfiles" / "termbud"
    if candidate.is_file() and os.access(candidate, os.X_OK):
        return str(candidate)
    return shutil.which("termbud") or "termbud"


def build_fzf_command(
    root: Path,
    *,
    scope: str,
    scope_file: Path,
    listen: Path | None = None,
    copy_cmd: str | None = None,
) -> list[str]:
    """Construct the `fzf` argv for `termbud beads browse`."""
    termbud_bin = shlex.quote(_resolve_termbud_bin())
    root_q = shlex.quote(str(root))
    scope_q = shlex.quote(str(scope_file))
    _, default_copy = _platform_cmds()
    effective_copy = copy_cmd or default_copy

    list_cmd = f"{termbud_bin} beads _list --cwd {root_q} --scope-file {scope_q}"
    cycle_cmd = f"{termbud_bin} beads _list --cwd {root_q} --scope-file {scope_q} --cycle-scope"
    show_cmd = f"{termbud_bin} beads show {{1}} --no-watch --pager --cwd {root_q}"
    preview_cmd = f"bd -C {root_q} show --id={{1}}"

    args = [
        "fzf",
        "--ansi",
        "--layout",
        "reverse",
        "--no-multi",
        "--delimiter",
        "\t",
        "--with-nth",
        "2",
        "--id-nth",
        "1",
        "--prompt",
        f"beads ({scope})> ",
        "--header",
        "enter: details  ctrl-y: copy id  ctrl-s: scope  ctrl-r: reload  esc: close",
        "--preview",
        preview_cmd,
        "--preview-window",
        "right:55%:wrap",
        f"--bind=enter:execute({show_cmd})",
        f"--bind=ctrl-y:execute-silent(printf '%s' {{1}} | {effective_copy})",
        f"--bind=ctrl-r:reload({list_cmd})+refresh-preview",
        f"--bind=ctrl-s:reload({cycle_cmd})",
    ]
    if listen is not None:
        args.extend(["--listen", str(listen)])
    return args


def run_browse(
    *,
    cwd: Path | None = None,
    listen: Path | None = None,
    owner_pid: int | None = None,
    scope: str = "session",
    auto_opened: bool = False,
    base_state_dir: Path | None = None,
) -> int:
    """Launch the interactive `fzf` Beads browser."""
    root = find_beads_root(cwd)
    if root is None:
        print("termbud: not in a Beads repository (no .beads directory found)", file=sys.stderr)
        return 1

    session_name = os.environ.get("ZELLIJ_SESSION_NAME", "").strip() or None
    scope_file = (
        listen.with_suffix(".scope")
        if listen is not None
        else Path(tempfile.gettempdir()) / f"termbud-beads-scope-{os.getpid()}"
    )
    with contextlib.suppress(OSError):
        scope_file.parent.mkdir(parents=True, exist_ok=True)
        scope_file.write_text(scope + "\n", encoding="utf-8")

    stop_event = threading.Event()
    if listen is not None:
        listen.parent.mkdir(parents=True, exist_ok=True)
        with contextlib.suppress(OSError):
            listen.unlink()
        if owner_pid is not None:
            register_owner(listen, owner_pid)
        if active_owners(listen):
            _start_owner_watchdog(listen, stop_event)

    # Never lock Zellij mode when auto-opened unfocused, or we would lock the user's active pane.
    if not auto_opened and "ZELLIJ" in os.environ:
        atexit.register(lambda: _zellij("switch-mode", "normal"))
        _zellij("switch-mode", "locked")

    initial_lines = render_browse_lines(
        root,
        scope=scope,
        session_name=session_name,
        base_state_dir=base_state_dir,
    )
    fzf_cmd = build_fzf_command(root, scope=scope, scope_file=scope_file, listen=listen)
    try:
        result = subprocess.run(
            fzf_cmd,
            input="\n".join(initial_lines),
            text=True,
            check=False,
        )
        return result.returncode
    finally:
        stop_event.set()
        if listen is not None:
            with contextlib.suppress(OSError):
                listen.unlink()
        with contextlib.suppress(OSError):
            scope_file.unlink()
