from __future__ import annotations

import atexit
import json
import os
import shlex
import shutil
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

import typer

from termbud.beads import (
    extract_recent_bead_ids,
    find_beads_root,
    resolve_bd_cmd,
    resolve_prefix,
)
from termbud.beads_browse import SCOPES, cycle_scope, read_scope, render_browse_lines, run_browse
from termbud.beads_watch import PaneBeadMention, PaneBeadsWatcher
from termbud.zellij import _platform_cmds, _zellij
from termbud.zellij_client import ZellijClient, ZellijError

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


def _pick_pane_fzf_args(
    bd_cmd: Sequence[str],
    root: Path,
    copy_cmd: str,
) -> list[str]:
    preview_cmd = f"{shlex.join([*bd_cmd, '-C', str(root), 'show'])} --id={{1}}"
    return [
        "fzf",
        "--ansi",
        "--prompt",
        "beads> ",
        "--header",
        "enter: open  ctrl-y: copy id  esc: quit",
        "--delimiter",
        "\t",
        "--with-nth",
        "2..",
        "--preview",
        preview_cmd,
        "--preview-window",
        "right:55%:wrap",
        f"--bind=ctrl-y:execute-silent(printf '%s' {{1}} | {copy_cmd})",
        "--no-multi",
        "--layout",
        "reverse",
    ]


def _format_picker_input(entries: Sequence[tuple[str, str]]) -> str:
    return "\n".join(f"{issue_id}\t{summary}" for issue_id, summary in entries)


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

    _, copy_cmd = _platform_cmds()
    in_zellij = "ZELLIJ" in os.environ
    if in_zellij:
        atexit.register(lambda: _zellij("switch-mode", "normal"))
        _zellij("switch-mode", "locked")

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
            _zellij("switch-mode", "normal")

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
) -> None:
    """Open an interactive live fzf browser for recently mentioned Beads issues."""
    if scope not in SCOPES:
        print(f"termbud: invalid scope {scope!r} (expected one of {', '.join(SCOPES)})", file=sys.stderr)
        raise typer.Exit(2)

    code = run_browse(
        cwd=cwd,
        listen=listen,
        owner_pid=owner_pid,
        scope=scope,
        auto_opened=auto_opened,
    )
    if code not in {0, 130}:
        raise typer.Exit(code)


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
        on_mention=_emit,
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
