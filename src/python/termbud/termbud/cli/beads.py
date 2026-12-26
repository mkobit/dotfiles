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
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Protocol

import typer

from termbud.hooks.beads import (
    active_owners,
    register_owner,
    send_fzf_action,
    socket_path,
)
from termbud.lib.beads import (
    extract_recent_bead_ids,
    find_beads_root,
    get_project_id,
    load_mentions,
    resolve_bd_cmd,
    resolve_prefix,
)
from termbud.lib.zellij import (
    PaneBeadMention,
    PaneBeadsWatcher,
    PaneSummary,
    ZellijClient,
    ZellijError,
    platform_cmds,
    zellij_action,
)

app = typer.Typer(help="Beads helpers and viewer commands")

SCOPES: tuple[str, ...] = ("session", "repo", "ready")
_DIM = "\033[2m"
_CYAN = "\033[36m"
_RESET = "\033[0m"


def _pager_cmd() -> list[str] | None:
    raw = os.environ.get("PAGER", "").strip()
    if raw:
        parts = shlex.split(raw)
        if parts and shutil.which(parts[0]) is not None:
            return parts
    if shutil.which("less") is not None:
        return ["less", "-R"]
    return None


def _run_show(
    bd_cmd: Sequence[str],
    root: Path,
    issue_id: str,
    *,
    watch: bool,
    pager: bool,
) -> None:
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


def _capture_pane_text(
    *,
    from_file: Path | None,
    all_scrollback: bool,
    pane_id: str | None,
) -> str:
    if from_file is not None:
        try:
            return from_file.read_text(encoding="utf-8", errors="replace")
        except OSError as error:
            msg = f"cannot read capture file {from_file}: {error}"
            raise RuntimeError(msg) from error

    if "ZELLIJ" not in os.environ:
        msg = "must be run inside a Zellij session (or pass --from-file)"
        raise RuntimeError(msg)

    command = ["zellij", "action", "dump-screen"]
    if pane_id is not None:
        command.extend(["-p", pane_id])
    if all_scrollback:
        command.append("--full")

    try:
        capture = subprocess.run(command, capture_output=True, text=True, check=False)
    except OSError as error:
        msg = f"cannot run zellij dump-screen: {error}"
        raise RuntimeError(msg) from error

    if capture.returncode != 0:
        detail = capture.stderr.strip() or f"zellij exited with status {capture.returncode}"
        msg = f"cannot capture pane scrollback: {detail}"
        raise RuntimeError(msg)

    return capture.stdout


def _enrich_bead_ids(
    bd_cmd: Sequence[str],
    root: Path,
    ids: Sequence[str],
) -> list[tuple[str, str]]:
    """Batch-enrich candidate IDs with `bd show --short`, pruning false positives."""
    if not ids:
        return []

    cmd = [*bd_cmd, "-C", str(root), "show", "--short", *(f"--id={bid}" for bid in ids)]
    try:
        result = subprocess.run(cmd, cwd=root, capture_output=True, text=True, check=False)
    except OSError:
        return []

    requested = set(ids)
    by_id: dict[str, str] = {}
    for raw_line in result.stdout.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        tokens = line.split()
        matched_id: str | None = None
        if len(tokens) >= 2 and tokens[1] in requested:
            matched_id = tokens[1]
        else:
            for token in tokens:
                if token in requested:
                    matched_id = token
                    break
        if matched_id is not None and matched_id not in by_id:
            by_id[matched_id] = line

    return [(bid, by_id[bid]) for bid in ids if bid in by_id]


def _resolve_bat_bin() -> str | None:
    return shutil.which("bat")


def _fzf_preview_args(bd_cmd: Sequence[str], root: Path) -> list[str]:
    """Build shared fzf preview and toggle bindings (`^d` deps, `^v` show, `^b` md, `^/` layout)."""
    bd_base = shlex.join([*bd_cmd, "-C", str(root)])
    show_preview = f"{bd_base} show --id={{1}}"
    deps_preview = f"{bd_base} dep tree {{1}} --direction=both"
    bat_bin = _resolve_bat_bin()
    if bat_bin is not None:
        md_preview = (
            f"{bd_base} show --id={{1}} --no-color | {shlex.quote(bat_bin)} -l markdown --style=plain --color=always"
        )
    else:
        md_preview = show_preview

    return [
        "--preview",
        show_preview,
        # <45 preview cols corresponds to ~<82 pane cols at 55% width.
        "--preview-window",
        "right:55%:wrap,<45(down:60%:wrap)",
        "--preview2",
        deps_preview,
        "--preview2-window",
        "40%:wrap:hidden",
        "--preview2-label",
        " deps ",
        "--bind=ctrl-d:toggle-preview2",
        f"--bind=ctrl-v:change-preview({show_preview})",
        f"--bind=ctrl-b:change-preview({md_preview})",
        "--bind=ctrl-/:change-preview-window(right:55%:wrap|down:60%:wrap|hidden)",
        "--bind=alt-j:preview2-down,alt-k:preview2-up",
    ]


def _pick_pane_fzf_args(
    bd_cmd: Sequence[str],
    root: Path,
    copy_cmd: str,
) -> list[str]:
    return [
        "fzf",
        "--ansi",
        "--prompt",
        "beads> ",
        "--header",
        "Enter open · ^d deps · ^v show · ^b md · ^/ layout · ^y copy",
        "--delimiter",
        "\t",
        "--with-nth",
        "2..",
        *_fzf_preview_args(bd_cmd, root),
        f"--bind=ctrl-y:execute-silent(printf '%s' {{1}} | {copy_cmd})",
        "--no-multi",
        "--layout",
        "reverse",
    ]


def _format_picker_input(entries: Sequence[tuple[str, str]]) -> str:
    return "\n".join(f"{issue_id}\t{summary}" for issue_id, summary in entries)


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


class _PaneLister(Protocol):
    def list_panes(self, *, all_fields: bool = True) -> list[PaneSummary]: ...


class _ToggleZellijClient(_PaneLister, Protocol):
    def focus_pane_id(self, pane_id: str) -> None: ...

    def new_pane(
        self,
        command: Sequence[str] = (),
        *,
        floating: bool = False,
        no_focus: bool = False,
        close_on_exit: bool = False,
        cwd: Path | str | None = None,
        name: str | None = None,
        direction: str | None = None,
        x: str | int | None = None,
        y: str | int | None = None,
        width: str | int | None = None,
        height: str | int | None = None,
        pinned: bool | None = None,
        tab_id: str | int | None = None,
    ) -> str: ...


def _normalize_terminal_pane_id(pane_id: str) -> str:
    return pane_id.strip().removeprefix("terminal_")


def _pane_cwd(pane: PaneSummary) -> Path | None:
    if pane.cwd is not None and pane.cwd.strip():
        return Path(pane.cwd)
    raw_pane_cwd = pane.raw.get("pane_cwd")
    if isinstance(raw_pane_cwd, str) and raw_pane_cwd.strip():
        return Path(raw_pane_cwd.strip())
    cmd_state = pane.raw.get("command_state")
    if isinstance(cmd_state, Mapping):
        cwd_info = cmd_state.get("cwd")
        if isinstance(cwd_info, Mapping):
            path_val = cwd_info.get("path")
            if isinstance(path_val, str) and path_val.strip():
                return Path(path_val.strip())
    return None


def _is_beads_browser_pane(pane: PaneSummary) -> bool:
    if pane.is_plugin or pane.exited:
        return False
    if pane.title.strip() == "Beads":
        return True
    cmd_candidates: list[str] = [pane.command or ""]
    for key in ("pane_command", "terminal_command"):
        val = pane.raw.get(key)
        if isinstance(val, str):
            cmd_candidates.append(val)
        elif isinstance(val, list):
            cmd_candidates.append(" ".join(str(part) for part in val))
    cmd_state = pane.raw.get("command_state")
    if isinstance(cmd_state, Mapping):
        running = cmd_state.get("running")
        if isinstance(running, Mapping):
            cmd_obj = running.get("command")
            if isinstance(cmd_obj, Mapping) and isinstance(cmd_obj.get("text"), str):
                cmd_candidates.append(cmd_obj["text"])
    return any("beads browse" in cmd for cmd in cmd_candidates)


def _active_tab_id_from_cli() -> str | None:
    try:
        res = subprocess.run(
            ["zellij", "action", "list-tabs", "--json"],
            capture_output=True,
            text=True,
            check=False,
        )
        tabs = json.loads(res.stdout) if res.returncode == 0 and res.stdout.strip() else None
    except OSError, json.JSONDecodeError:
        return None
    if not isinstance(tabs, list):
        return None
    for tab in tabs:
        if isinstance(tab, Mapping) and tab.get("active") is True:
            tab_id = tab.get("tab_id")
            if isinstance(tab_id, int) and not isinstance(tab_id, bool):
                return str(tab_id)
            if isinstance(tab_id, str) and tab_id.strip():
                return tab_id.strip()
    return None


def _resolve_current_tab_id(panes: Sequence[PaneSummary], current_pane_id: str | None) -> str | None:
    if current_pane_id is not None and current_pane_id:
        norm_current = _normalize_terminal_pane_id(current_pane_id)
        for pane in panes:
            if (
                not pane.is_plugin
                and _normalize_terminal_pane_id(pane.pane_id) == norm_current
                and pane.tab_id is not None
                and pane.tab_id
            ):
                return pane.tab_id
    active_tab = _active_tab_id_from_cli()
    if active_tab is not None:
        return active_tab
    for pane in panes:
        if not pane.is_plugin and not pane.exited and pane.is_focused and pane.tab_id is not None and pane.tab_id:
            return pane.tab_id
    return None


def toggle_beads_drawer(
    *,
    cwd: Path | None = None,
    pane_id: str | None = None,
    client: _ToggleZellijClient | None = None,
) -> str:
    """Toggle, focus, or spawn the right-side Beads drawer in the active Zellij tab.

    Returns one of: `"not-in-zellij"`, `"toggled-floating"`, `"focused-embedded"`,
    `"no-beads-repo"`, or `"spawned"`.
    """
    if "ZELLIJ" not in os.environ:
        return "not-in-zellij"

    zellij: _ToggleZellijClient = client if client is not None else ZellijClient()
    try:
        panes = zellij.list_panes(all_fields=True)
    except ZellijError, OSError:
        panes = []

    current_pane_id = pane_id if pane_id is not None else (os.environ.get("ZELLIJ_PANE_ID", "").strip() or None)
    current_tab_id = _resolve_current_tab_id(panes, current_pane_id)
    tab_panes = [
        pane
        for pane in panes
        if not pane.is_plugin and not pane.exited and (current_tab_id is None or pane.tab_id == current_tab_id)
    ]

    for pane in tab_panes:
        if _is_beads_browser_pane(pane):
            if pane.is_floating:
                zellij_action("toggle-floating-panes")
                return "toggled-floating"
            with contextlib.suppress(ZellijError, OSError):
                zellij.focus_pane_id(pane.pane_id)
            return "focused-embedded"

    resolved_cwd: Path | None = cwd
    if resolved_cwd is None:
        norm_current = (
            _normalize_terminal_pane_id(current_pane_id) if current_pane_id is not None and current_pane_id else None
        )
        focused_candidates = [pane for pane in tab_panes if pane.is_focused]
        if norm_current is not None:
            focused_candidates.sort(key=lambda p: _normalize_terminal_pane_id(p.pane_id) == norm_current)
        for pane in focused_candidates:
            candidate = _pane_cwd(pane)
            if candidate is not None:
                resolved_cwd = candidate
                break
    if resolved_cwd is None:
        resolved_cwd = Path.cwd()

    root = find_beads_root(resolved_cwd)
    if root is None:
        return "no-beads-repo"

    with contextlib.suppress(ZellijError, OSError):
        zellij.new_pane(
            [
                _resolve_termbud_bin(),
                "beads",
                "browse",
                "--listen-auto",
                "--stay-open",
                "--watch-panes",
            ],
            floating=True,
            no_focus=False,
            close_on_exit=True,
            name="Beads",
            x="65%",
            y="2%",
            width="34%",
            height="94%",
            cwd=root,
        )
    return "spawned"


def is_pane_floating(
    pane_id: str | None = None,
    *,
    client: _PaneLister | None = None,
) -> bool:
    """Return True if the current (or given) Zellij terminal pane is floating."""
    raw_id = pane_id if pane_id is not None else os.environ.get("ZELLIJ_PANE_ID", "")
    target_id = _normalize_terminal_pane_id(raw_id)
    if not target_id:
        return False

    zellij = client if client is not None else ZellijClient()
    try:
        panes = zellij.list_panes(all_fields=False)
    except ZellijError, OSError:
        return False

    for pane in panes:
        if pane.is_plugin:
            continue
        if _normalize_terminal_pane_id(pane.pane_id) == target_id:
            return pane.is_floating
    return False


def handle_stay_open_esc(
    pane_id: str | None = None,
    *,
    client: _PaneLister | None = None,
) -> str:
    """Handle `Esc` in `--stay-open` mode.

    Hides floating panes only when this terminal pane is currently floating;
    otherwise returns `clear-query` so embedded panes never toggle unrelated
    floating panes.
    """
    if "ZELLIJ" in os.environ and is_pane_floating(pane_id, client=client):
        zellij_action("hide-floating-panes")
        return ""
    return "clear-query"


def build_fzf_command(
    root: Path,
    *,
    scope: str,
    scope_file: Path,
    listen: Path | None = None,
    copy_cmd: str | None = None,
    bd_cmd: Sequence[str] | None = None,
    stay_open: bool = False,
) -> list[str]:
    """Construct the `fzf` argv for `termbud beads browse`."""
    termbud_bin = shlex.quote(_resolve_termbud_bin())
    root_q = shlex.quote(str(root))
    scope_q = shlex.quote(str(scope_file))
    _, default_copy = platform_cmds()
    effective_copy = copy_cmd or default_copy
    effective_bd = bd_cmd or ("bd",)

    list_cmd = f"{termbud_bin} beads _list --cwd {root_q} --scope-file {scope_q}"
    cycle_cmd = f"{termbud_bin} beads _list --cwd {root_q} --scope-file {scope_q} --cycle-scope"
    show_cmd = f"{termbud_bin} beads show {{1}} --no-watch --pager --cwd {root_q}"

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
        "Enter open · ^d deps · ^v show · ^b md · ^/ layout · ^y copy\n^s scope · ^r reload · Esc hide/clear · ^q close",
        *_fzf_preview_args(effective_bd, root),
        f"--bind=enter:execute({show_cmd})",
        f"--bind=ctrl-y:execute-silent(printf '%s' {{1}} | {effective_copy})",
        f"--bind=ctrl-r:reload({list_cmd})+refresh-preview+refresh-preview2",
        f"--bind=ctrl-s:reload({cycle_cmd})",
    ]
    if stay_open:
        if "ZELLIJ" in os.environ:
            args.append(f"--bind=esc:transform({termbud_bin} beads _esc)")
        else:
            args.append("--bind=esc:clear-query")
        args.append("--bind=ctrl-q:abort")
    if listen is not None:
        args.extend(["--listen", str(listen)])
    return args


def _run_watcher_safe(watcher: PaneBeadsWatcher) -> None:
    with contextlib.suppress(ZellijError):
        watcher.watch()


def run_browse(
    *,
    cwd: Path | None = None,
    listen: Path | None = None,
    listen_auto: bool = False,
    owner_pid: int | None = None,
    scope: str = "session",
    auto_opened: bool = False,
    stay_open: bool = False,
    watch_panes: bool = False,
    base_state_dir: Path | None = None,
    base_runtime_dir: Path | None = None,
) -> int:
    """Launch the interactive `fzf` Beads browser."""
    root = find_beads_root(cwd)
    if root is None:
        if stay_open:
            return 0
        print("termbud: not in a Beads repository (no .beads directory found)", file=sys.stderr)
        return 1

    session_name = os.environ.get("ZELLIJ_SESSION_NAME", "").strip() or None
    effective_listen = listen
    if effective_listen is None and (listen_auto or watch_panes):
        effective_listen = socket_path(
            session_name or "default",
            get_project_id(root),
            base_runtime_dir=base_runtime_dir,
        )

    scope_file = (
        effective_listen.with_suffix(".scope")
        if effective_listen is not None
        else Path(tempfile.gettempdir()) / f"termbud-beads-scope-{os.getpid()}"
    )
    with contextlib.suppress(OSError):
        scope_file.parent.mkdir(parents=True, exist_ok=True)
        scope_file.write_text(scope + "\n", encoding="utf-8")

    stop_event = threading.Event()
    if effective_listen is not None:
        effective_listen.parent.mkdir(parents=True, exist_ok=True)
        with contextlib.suppress(OSError):
            effective_listen.unlink()
        if owner_pid is not None:
            register_owner(effective_listen, owner_pid)
        if active_owners(effective_listen):
            _start_owner_watchdog(effective_listen, stop_event)

    watcher: PaneBeadsWatcher | None = None
    watcher_thread: threading.Thread | None = None
    if watch_panes and "ZELLIJ" in os.environ:
        self_pane_id = os.environ.get("ZELLIJ_PANE_ID", "").strip()
        exclude_ids = (self_pane_id,) if self_pane_id else ()
        watcher = PaneBeadsWatcher(
            ZellijClient(session=session_name),
            session_name=session_name or "default",
            state_dir=base_state_dir,
            anchor_root=root,
            exclude_pane_ids=exclude_ids,
            reload_on_mention=True,
            reload_socket=effective_listen,
            reload_scope_file=scope_file,
            base_runtime_dir=base_runtime_dir,
            stop_event=stop_event,
        )
        watcher_thread = threading.Thread(
            target=_run_watcher_safe,
            args=(watcher,),
            name="beads-pane-watcher",
            daemon=True,
        )
        watcher_thread.start()

    if not auto_opened and not stay_open and not listen_auto and "ZELLIJ" in os.environ:
        atexit.register(lambda: zellij_action("switch-mode", "normal"))
        zellij_action("switch-mode", "locked")

    initial_lines = render_browse_lines(
        root,
        scope=scope,
        session_name=session_name,
        base_state_dir=base_state_dir,
    )
    bd_cmd = resolve_bd_cmd(root)
    fzf_cmd = build_fzf_command(
        root,
        scope=scope,
        scope_file=scope_file,
        listen=effective_listen,
        bd_cmd=bd_cmd,
        stay_open=stay_open,
    )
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
        if watcher is not None:
            watcher.stop()
        if watcher_thread is not None:
            watcher_thread.join(timeout=2.0)
        if effective_listen is not None:
            with contextlib.suppress(OSError):
                effective_listen.unlink()
        with contextlib.suppress(OSError):
            scope_file.unlink()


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

    _run_show(bd_cmd, root, issue_id, watch=watch, pager=pager)


@app.command("pick-pane")
def pick_pane_cmd(
    cwd: Path | None = typer.Option(
        None,
        "--cwd",
        help="Directory to resolve the Beads repository from (defaults to current directory)",
    ),
    all_scrollback: bool = typer.Option(
        True,
        "--all-scrollback/--visible-only",
        help="Capture full scrollback instead of only the visible viewport",
    ),
    from_file: Path | None = typer.Option(
        None,
        "--from-file",
        help="Read captured pane text from file (written by DumpScreen before Run)",
    ),
    pane_id: str | None = typer.Option(
        None,
        "--pane-id",
        help="Explicit Zellij pane ID to capture with `zellij action dump-screen`",
    ),
) -> None:
    """Pick a Bead ID from Zellij pane scrollback and preview or open it."""
    root = find_beads_root(cwd=cwd)
    if root is None:
        print("termbud: not in a Beads repository (no .beads directory found)", file=sys.stderr)
        raise typer.Exit(1)

    prefix = resolve_prefix(root=root)
    if prefix is None:
        print("termbud: could not resolve Beads prefix for repository", file=sys.stderr)
        raise typer.Exit(1)

    bd_cmd = resolve_bd_cmd(root)
    if bd_cmd is None:
        print("termbud: bd not found on PATH or via mise", file=sys.stderr)
        raise typer.Exit(1)

    try:
        scrollback = _capture_pane_text(
            from_file=from_file,
            all_scrollback=all_scrollback,
            pane_id=pane_id,
        )
    except RuntimeError as error:
        print(f"termbud: {error}", file=sys.stderr)
        raise typer.Exit(1) from error

    candidate_ids = extract_recent_bead_ids(scrollback, prefix)
    if not candidate_ids:
        raise typer.Exit(0)

    entries = _enrich_bead_ids(bd_cmd, root, candidate_ids)
    if not entries:
        raise typer.Exit(0)

    _, copy_cmd = platform_cmds()
    in_zellij = "ZELLIJ" in os.environ
    if in_zellij:
        atexit.register(lambda: zellij_action("switch-mode", "normal"))
        zellij_action("switch-mode", "locked")

    try:
        result = subprocess.run(
            _pick_pane_fzf_args(bd_cmd, root, copy_cmd),
            input=_format_picker_input(entries),
            text=True,
            stdout=subprocess.PIPE,
            check=False,
        )
    finally:
        if in_zellij:
            zellij_action("switch-mode", "normal")

    selected = result.stdout.strip()
    if result.returncode == 0 and selected:
        selected_id = selected.split("\t", 1)[0].strip()
        if selected_id:
            _run_show(bd_cmd, root, selected_id, watch=True, pager=False)


@app.command("browse")
def browse_cmd(
    listen: Path | None = typer.Option(
        None,
        "--listen",
        help="Unix domain socket path for live `fzf --listen` reload and abort actions",
    ),
    listen_auto: bool = typer.Option(
        False,
        "--listen-auto",
        help="Derive deterministic `fzf --listen` socket from Zellij session and repo project ID",
    ),
    owner_pid: int | None = typer.Option(
        None,
        "--owner-pid",
        help="Agent process PID owning this auto-opened pane (auto-closes when all owners exit)",
    ),
    cwd: Path | None = typer.Option(
        None,
        "--cwd",
        help="Directory to resolve the Beads repository from (defaults to current directory)",
    ),
    scope: str = typer.Option(
        "session",
        "--scope",
        help="Initial list scope: session, repo, or ready",
    ),
    auto_opened: bool = typer.Option(
        False,
        "--auto-opened",
        help="Opened unfocused by a hook; skips switching Zellij to locked mode",
    ),
    stay_open: bool = typer.Option(
        False,
        "--stay-open",
        help=(
            "Pre-placed layout mode: exit 0 outside Beads repos, hide on Esc when floating "
            "(clear query when embedded), and skip locking Zellij mode"
        ),
    ),
    watch_panes: bool = typer.Option(
        False,
        "--watch-panes/--no-watch-panes",
        help="Watch Zellij panes in the background and live-reload fzf on new mentions",
    ),
) -> None:
    """Open an interactive live fzf browser for recently mentioned Beads issues."""
    if scope not in SCOPES:
        print(f"termbud: invalid scope {scope!r} (expected one of {', '.join(SCOPES)})", file=sys.stderr)
        raise typer.Exit(2)

    code = run_browse(
        cwd=cwd,
        listen=listen,
        listen_auto=listen_auto,
        owner_pid=owner_pid,
        scope=scope,
        auto_opened=auto_opened,
        stay_open=stay_open,
        watch_panes=watch_panes,
    )
    if code not in {0, 130}:
        raise typer.Exit(code)


@app.command("toggle")
def toggle_cmd(
    cwd: Path | None = typer.Option(
        None,
        "--cwd",
        help="Directory to resolve the Beads repository from when spawning a new drawer",
    ),
) -> None:
    """Toggle, focus, or spawn the right-side Beads drawer in the active Zellij tab."""
    toggle_beads_drawer(cwd=cwd)


@app.command("_esc", hidden=True)
def esc_cmd(
    pane_id: str | None = typer.Option(None, "--pane-id"),
) -> None:
    """Handle Esc in `--stay-open` mode: hide if floating, else emit `clear-query`."""
    action = handle_stay_open_esc(pane_id=pane_id)
    if action:
        print(action)


@app.command("_list", hidden=True)
def list_cmd(
    cwd: Path | None = typer.Option(None, "--cwd"),
    scope: str = typer.Option("session", "--scope"),
    scope_file: Path | None = typer.Option(None, "--scope-file"),
    cycle_scope_flag: bool = typer.Option(False, "--cycle-scope"),
) -> None:
    """Emit tab-delimited fzf rows for `termbud beads browse` reload actions."""
    root = find_beads_root(cwd=cwd)
    if root is None:
        raise typer.Exit(0)

    if cycle_scope_flag and scope_file is not None:
        effective_scope = cycle_scope(scope_file, current_default=scope)
    else:
        effective_scope = read_scope(scope_file, default=scope)

    session_name = os.environ.get("ZELLIJ_SESSION_NAME", "").strip() or None
    for line in render_browse_lines(root, scope=effective_scope, session_name=session_name):
        print(line)


@app.command("watch-panes")
def watch_panes_cmd(
    session: str | None = typer.Option(
        None,
        "--session",
        "-s",
        help="Target Zellij session name (defaults to active $ZELLIJ_SESSION_NAME)",
    ),
    cwd: Path | None = typer.Option(
        None,
        "--cwd",
        help="Anchor watching to the Beads repository containing this directory (including its git worktrees)",
    ),
    exclude_pane_ids: list[str] | None = typer.Option(
        None,
        "--exclude-pane-id",
        help="Zellij pane ID to exclude from watching (repeatable)",
    ),
    once: bool = typer.Option(
        False,
        "--once",
        help="Scan all current terminal panes once via dump-screen and exit",
    ),
    scrollback: int = typer.Option(
        0,
        "--scrollback",
        min=0,
        help="Include last N scrollback lines on initial subscribe (0 = viewport only)",
    ),
    full_scrollback: bool = typer.Option(
        False,
        "--full-scrollback",
        help="Include full scrollback when scanning or subscribing",
    ),
    state_dir: Path | None = typer.Option(
        None,
        "--state-dir",
        help="Override Beads mentions feed directory (default: $XDG_STATE_HOME/termbud/beads)",
    ),
    reload_fzf: bool = typer.Option(
        True,
        "--reload/--no-reload",
        help="Trigger live fzf reload over the session socket when new mentions are appended",
    ),
    json_output: bool = typer.Option(
        False,
        "--json",
        help="Print discovered mentions as JSON lines to stdout",
    ),
    quiet: bool = typer.Option(
        False,
        "--quiet",
        "-q",
        help="Do not print discovered mentions to stdout (still appends to feed)",
    ),
) -> None:
    """Watch Zellij panes for repo-scoped Bead IDs and append them to the mentions feed."""
    if session is None and "ZELLIJ" not in os.environ:
        print("termbud: must be run inside a Zellij session or specify --session", file=sys.stderr)
        raise typer.Exit(1)

    anchor_root: Path | None = None
    if cwd is not None:
        anchor_root = find_beads_root(cwd)
        if anchor_root is None:
            print("termbud: not in a Beads repository (no .beads directory found)", file=sys.stderr)
            raise typer.Exit(1)

    excluded: list[str] = list(exclude_pane_ids or ())
    if session is None:
        self_pane_id = os.environ.get("ZELLIJ_PANE_ID", "").strip()
        if self_pane_id:
            excluded.append(self_pane_id)

    client = ZellijClient(session=session)

    def _emit(mention: PaneBeadMention) -> None:
        if quiet:
            return
        if json_output:
            print(json.dumps(mention.to_ndjson_record(), separators=(",", ":")), flush=True)
        else:
            print(f"{mention.pane_id}\t{mention.bead_id}\t{mention.repo_root}", flush=True)

    watcher = PaneBeadsWatcher(
        client,
        session_name=session or os.environ.get("ZELLIJ_SESSION_NAME", ""),
        state_dir=state_dir,
        anchor_root=anchor_root,
        exclude_pane_ids=excluded,
        on_mention=_emit,
        reload_on_mention=reload_fzf,
    )

    try:
        if once:
            watcher.scan_once(full_scrollback=full_scrollback)
            return
        sub_scrollback: int | bool = True if full_scrollback else (scrollback if scrollback > 0 else False)
        watcher.watch(scrollback=sub_scrollback)
    except KeyboardInterrupt:
        raise typer.Exit(0) from None
    except ZellijError as err:
        print(f"termbud: zellij error: {err}", file=sys.stderr)
        raise typer.Exit(1) from err
