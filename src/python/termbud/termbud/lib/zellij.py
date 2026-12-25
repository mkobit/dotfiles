from __future__ import annotations

import contextlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Collection, Generator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from termbud.hooks.beads import reload_browser
from termbud.lib.beads import (
    append_mentions,
    extract_bead_ids,
    find_beads_root,
    get_project_id,
    resolve_prefix,
)

DEFAULT_EVENT_TYPES: tuple[str, ...] = (
    "pane_opened",
    "pane_closed",
    "pane_focused",
    "pane_exited",
    "pane_cwd_changed",
    "pane_command_changed",
    "tab_focused",
    "session_ending",
)


def platform_cmds() -> tuple[str, str]:
    """Return `(open_cmd, copy_cmd)` appropriate for the current platform."""
    if sys.platform == "darwin":
        return "open", "pbcopy"
    if "microsoft" in os.uname().release.lower():
        return "wslview", "clip.exe"
    if bool(os.environ.get("WAYLAND_DISPLAY")) or shutil.which("wl-copy") is not None:
        return "xdg-open", "wl-copy"
    return "xdg-open", "xclip -selection clipboard"


def zellij_action(*args: str) -> None:
    """Run a best-effort `zellij action <args...>` command."""
    with contextlib.suppress(OSError):
        subprocess.run(["zellij", "action", *args], capture_output=True, check=False)


class ZellijError(RuntimeError):
    """Raised when a Zellij CLI invocation fails."""

    def __init__(self, message: str, *, command: Sequence[str], returncode: int, stderr: str = "") -> None:
        super().__init__(message)
        self.command = tuple(command)
        self.returncode = returncode
        self.stderr = stderr


@dataclass(frozen=True, slots=True)
class PaneSummary:
    """Normalized metadata for a Zellij pane from `list-panes --json` or `initial_state`."""

    pane_id: str
    title: str = ""
    cwd: str | None = None
    command: str | None = None
    tab_id: str | None = None
    is_focused: bool = False
    is_floating: bool = False
    is_plugin: bool = False
    exited: bool = False
    raw: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class PaneOpenedEvent:
    pane_id: str
    tab_id: str | None = None
    title: str = ""
    cwd: str | None = None
    is_floating: bool = False
    is_plugin: bool = False
    raw: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class PaneClosedEvent:
    pane_id: str
    raw: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class PaneFocusedEvent:
    pane_id: str
    tab_id: str | None = None
    raw: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class PaneExitedEvent:
    pane_id: str
    exit_status: int | None = None
    raw: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class PaneCwdChangedEvent:
    pane_id: str
    cwd: str
    raw: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class PaneCommandChangedEvent:
    pane_id: str
    command: tuple[str, ...]
    is_foreground: bool = True
    raw: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class TabFocusedEvent:
    tab_id: str | None = None
    tab_name: str = ""
    position: int | None = None
    raw: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class SessionEndingEvent:
    raw: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class InitialStateEvent:
    panes: tuple[PaneSummary, ...]
    raw: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class UnknownZellijEvent:
    event_type: str
    raw: Mapping[str, Any] = field(default_factory=dict)


ZellijEvent = (
    PaneOpenedEvent
    | PaneClosedEvent
    | PaneFocusedEvent
    | PaneExitedEvent
    | PaneCwdChangedEvent
    | PaneCommandChangedEvent
    | TabFocusedEvent
    | SessionEndingEvent
    | InitialStateEvent
    | UnknownZellijEvent
)


@dataclass(frozen=True, slots=True)
class PaneRenderUpdate:
    """One render frame emitted by `zellij subscribe --format json`."""

    pane_id: str | None
    lines: tuple[str, ...]
    is_scrollback: bool = False
    raw: Mapping[str, Any] = field(default_factory=dict)

    @property
    def text(self) -> str:
        return "\n".join(self.lines)


def _as_str(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        text = value.strip()
        return text or None
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    return None


def _as_int(value: Any) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    if isinstance(value, str) and value.strip().lstrip("-").isdigit():
        return int(value.strip())
    return None


def _as_bool(value: Any, default: bool = False) -> bool:
    return value if isinstance(value, bool) else default


def _extract_pane_id(data: Mapping[str, Any]) -> str | None:
    for key in ("pane_id", "id"):
        val = _as_str(data.get(key))
        if val is not None:
            return val
    return None


def _parse_pane_summary(item: Mapping[str, Any]) -> PaneSummary | None:
    pane_id = _extract_pane_id(item)
    if pane_id is None:
        return None
    is_plugin = _as_bool(item.get("is_plugin"), default=pane_id.startswith("plugin_"))
    command_raw = item.get("command") or item.get("terminal_command")
    command = " ".join(str(part) for part in command_raw) if isinstance(command_raw, list) else _as_str(command_raw)
    return PaneSummary(
        pane_id=pane_id,
        title=_as_str(item.get("title")) or "",
        cwd=_as_str(item.get("cwd")),
        command=command,
        tab_id=_as_str(item.get("tab_id")),
        is_focused=_as_bool(item.get("is_focused") if "is_focused" in item else item.get("focused")),
        is_floating=_as_bool(item.get("is_floating") if "is_floating" in item else item.get("floating")),
        is_plugin=is_plugin,
        exited=_as_bool(item.get("exited")),
        raw=item,
    )


def parse_panes_json(raw_json: str) -> list[PaneSummary]:
    """Parse JSON output from `zellij action list-panes --json`."""
    if not raw_json.strip():
        return []
    try:
        parsed = json.loads(raw_json)
    except json.JSONDecodeError as err:
        msg = f"Invalid JSON from zellij list-panes: {err}"
        raise ZellijError(msg, command=("zellij", "action", "list-panes", "--json"), returncode=0) from err

    items: Sequence[Any]
    if isinstance(parsed, list):
        items = parsed
    elif isinstance(parsed, dict) and isinstance(parsed.get("panes"), list):
        items = parsed["panes"]
    else:
        return []

    summaries = (_parse_pane_summary(entry) for entry in items if isinstance(entry, Mapping))
    return [summary for summary in summaries if summary is not None]


def _parse_pane_opened(payload: Mapping[str, Any], raw: Mapping[str, Any]) -> ZellijEvent | None:
    pane_id = _extract_pane_id(payload)
    if pane_id is None:
        return None
    return PaneOpenedEvent(
        pane_id=pane_id,
        tab_id=_as_str(payload.get("tab_id")),
        title=_as_str(payload.get("title")) or "",
        cwd=_as_str(payload.get("cwd")),
        is_floating=_as_bool(payload.get("is_floating") if "is_floating" in payload else payload.get("floating")),
        is_plugin=_as_bool(payload.get("is_plugin"), default=pane_id.startswith("plugin_")),
        raw=raw,
    )


def _parse_pane_closed(payload: Mapping[str, Any], raw: Mapping[str, Any]) -> ZellijEvent | None:
    pane_id = _extract_pane_id(payload)
    return PaneClosedEvent(pane_id=pane_id, raw=raw) if pane_id is not None else None


def _parse_pane_focused(payload: Mapping[str, Any], raw: Mapping[str, Any]) -> ZellijEvent | None:
    pane_id = _extract_pane_id(payload)
    if pane_id is None:
        return None
    return PaneFocusedEvent(pane_id=pane_id, tab_id=_as_str(payload.get("tab_id")), raw=raw)


def _parse_pane_exited(payload: Mapping[str, Any], raw: Mapping[str, Any]) -> ZellijEvent | None:
    pane_id = _extract_pane_id(payload)
    if pane_id is None:
        return None
    return PaneExitedEvent(pane_id=pane_id, exit_status=_as_int(payload.get("exit_status")), raw=raw)


def _parse_pane_cwd_changed(payload: Mapping[str, Any], raw: Mapping[str, Any]) -> ZellijEvent | None:
    pane_id = _extract_pane_id(payload)
    cwd = _as_str(payload.get("cwd"))
    if pane_id is None or cwd is None:
        return None
    return PaneCwdChangedEvent(pane_id=pane_id, cwd=cwd, raw=raw)


def _parse_pane_command_changed(payload: Mapping[str, Any], raw: Mapping[str, Any]) -> ZellijEvent | None:
    pane_id = _extract_pane_id(payload)
    if pane_id is None:
        return None
    cmd_val = payload.get("command")
    if isinstance(cmd_val, list):
        command = tuple(str(part) for part in cmd_val)
    elif isinstance(cmd_val, str) and cmd_val.strip():
        command = (cmd_val.strip(),)
    else:
        command = ()
    return PaneCommandChangedEvent(
        pane_id=pane_id,
        command=command,
        is_foreground=_as_bool(payload.get("is_foreground"), default=True),
        raw=raw,
    )


def _parse_tab_focused(payload: Mapping[str, Any], raw: Mapping[str, Any]) -> ZellijEvent:
    return TabFocusedEvent(
        tab_id=_as_str(payload.get("tab_id")),
        tab_name=_as_str(payload.get("tab_name") or payload.get("name")) or "",
        position=_as_int(payload.get("position")),
        raw=raw,
    )


def _parse_session_ending(_payload: Mapping[str, Any], raw: Mapping[str, Any]) -> ZellijEvent:
    return SessionEndingEvent(raw=raw)


def _parse_initial_state(payload: Mapping[str, Any], raw: Mapping[str, Any]) -> ZellijEvent:
    raw_panes = payload.get("panes")
    panes = (
        tuple(
            summary
            for entry in raw_panes
            if isinstance(entry, Mapping)
            if (summary := _parse_pane_summary(entry)) is not None
        )
        if isinstance(raw_panes, list)
        else ()
    )
    return InitialStateEvent(panes=panes, raw=raw)


_EventParser = Callable[[Mapping[str, Any], Mapping[str, Any]], ZellijEvent | None]

_EVENT_PARSERS: Mapping[str, _EventParser] = {
    "pane_opened": _parse_pane_opened,
    "pane_closed": _parse_pane_closed,
    "pane_focused": _parse_pane_focused,
    "pane_exited": _parse_pane_exited,
    "pane_cwd_changed": _parse_pane_cwd_changed,
    "pane_command_changed": _parse_pane_command_changed,
    "tab_focused": _parse_tab_focused,
    "session_ending": _parse_session_ending,
    "initial_state": _parse_initial_state,
}


def parse_event_line(line: str) -> ZellijEvent | None:
    """Parse a single JSON line from `zellij events` into a typed event dataclass."""
    stripped = line.strip()
    if not stripped:
        return None
    try:
        data = json.loads(stripped)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, Mapping):
        return None

    event_type = _as_str(data.get("event")) or _as_str(data.get("type"))
    if event_type is None:
        return None

    payload: Mapping[str, Any] = data["payload"] if isinstance(data.get("payload"), Mapping) else data
    parser = _EVENT_PARSERS.get(event_type)
    parsed = parser(payload, data) if parser is not None else None
    return parsed if parsed is not None else UnknownZellijEvent(event_type=event_type, raw=data)


def _extract_lines_from_payload(data: Mapping[str, Any]) -> tuple[tuple[str, ...], bool]:
    for key, is_sb in (("scrollback", True), ("viewport", False), ("lines", False)):
        value = data.get(key)
        if isinstance(value, list):
            return (tuple(str(item) for item in value), is_sb)
        if isinstance(value, str):
            return (tuple(value.splitlines()), is_sb)

    for key in ("content", "text", "data"):
        value = data.get(key)
        if isinstance(value, str):
            return (tuple(value.splitlines()), False)

    return ((), False)


def parse_subscribe_line(line: str, *, default_pane_id: str | None = None) -> PaneRenderUpdate | None:
    """Parse one JSON line from `zellij subscribe --format json`."""
    stripped = line.strip()
    if not stripped:
        return None
    try:
        data = json.loads(stripped)
    except json.JSONDecodeError:
        return PaneRenderUpdate(pane_id=default_pane_id, lines=(line.rstrip("\r\n"),), is_scrollback=False)

    if isinstance(data, str):
        return PaneRenderUpdate(pane_id=default_pane_id, lines=tuple(data.splitlines()), is_scrollback=False)
    if not isinstance(data, Mapping):
        return None

    pane_id = _extract_pane_id(data) or default_pane_id
    lines, is_scrollback = _extract_lines_from_payload(data)
    if "is_scrollback" in data:
        is_scrollback = _as_bool(data.get("is_scrollback"), default=is_scrollback)
    return PaneRenderUpdate(pane_id=pane_id, lines=lines, is_scrollback=is_scrollback, raw=data)


@dataclass(frozen=True, slots=True)
class ZellijClient:
    """Typed Python wrapper for Zellij 0.46 `action`, `events`, and `subscribe`."""

    session: str | None = None
    zellij_bin: str = "zellij"

    def _base_cmd(self) -> list[str]:
        if self.session is not None and self.session:
            return [self.zellij_bin, "--session", self.session]
        return [self.zellij_bin]

    def _run(self, args: Sequence[str]) -> str:
        cmd = [*self._base_cmd(), *args]
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, check=False)
        except OSError as err:
            raise ZellijError(f"Failed to run {self.zellij_bin}: {err}", command=cmd, returncode=-1) from err
        if res.returncode != 0:
            detail = res.stderr.strip() or res.stdout.strip() or f"exited with status {res.returncode}"
            raise ZellijError(detail, command=cmd, returncode=res.returncode, stderr=res.stderr)
        return res.stdout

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
    ) -> str:
        """Open a new Zellij pane and return its created pane ID."""
        flag_pairs: tuple[tuple[str, str | None], ...] = (
            ("--direction", direction),
            ("--cwd", str(cwd) if cwd is not None else None),
            ("--name", name),
            ("--x", str(x) if x is not None else None),
            ("--y", str(y) if y is not None else None),
            ("--width", str(width) if width is not None else None),
            ("--height", str(height) if height is not None else None),
            ("--pinned", "true" if pinned is True else ("false" if pinned is False else None)),
            ("--tab-id", str(tab_id) if tab_id is not None else None),
        )
        bool_flags = [
            flag
            for flag, enabled in (
                ("--floating", floating),
                ("--no-focus", no_focus),
                ("--close-on-exit", close_on_exit),
            )
            if enabled
        ]
        value_flags = [token for flag, value in flag_pairs if value is not None for token in (flag, value)]
        trailing = ["--", *command] if command else []
        stdout = self._run(["action", "new-pane", *bool_flags, *value_flags, *trailing])
        return stdout.strip()

    def close_pane(self, pane_id: str | None = None) -> None:
        """Close the focused pane or a specific pane by ID."""
        args = ["action", "close-pane", *(("--pane-id", pane_id) if pane_id is not None else ())]
        self._run(args)

    def list_panes(self, *, all_fields: bool = True) -> list[PaneSummary]:
        """List panes in the session using `zellij action list-panes --json`."""
        args = ["action", "list-panes", "--json", *(("--all",) if all_fields else ())]
        return parse_panes_json(self._run(args))

    def dump_screen(
        self,
        *,
        pane_id: str | None = None,
        full: bool = False,
        ansi: bool = False,
        path: Path | str | None = None,
    ) -> str:
        """Capture viewport (and optionally scrollback) of a pane."""
        args = [
            "action",
            "dump-screen",
            *(("--pane-id", pane_id) if pane_id is not None else ()),
            *(("--full",) if full else ()),
            *(("--ansi",) if ansi else ()),
            *(("--path", str(path)) if path is not None else ()),
        ]
        return self._run(args)

    def focus_pane_id(self, pane_id: str) -> None:
        """Focus a specific pane by ID."""
        self._run(["action", "focus-pane-id", pane_id])

    def build_events_cmd(
        self,
        *,
        event_types: Sequence[str] = (),
        pane_ids: Sequence[str] = (),
        tab_ids: Sequence[str] = (),
        no_initial_state: bool = False,
    ) -> list[str]:
        """Construct the `zellij events` argv."""
        return [
            *self._base_cmd(),
            "events",
            *(("--type", *event_types) if event_types else ()),
            *(("--pane-id", *pane_ids) if pane_ids else ()),
            *(("--tab-id", *tab_ids) if tab_ids else ()),
            *(("--no-initial-state",) if no_initial_state else ()),
        ]

    def build_subscribe_cmd(
        self,
        pane_id: str,
        *,
        scrollback: int | bool = False,
        ansi: bool = False,
    ) -> list[str]:
        """Construct the `zellij subscribe` argv."""
        if isinstance(scrollback, bool):
            scrollback_args: tuple[str, ...] = ("--scrollback",) if scrollback else ()
        elif scrollback > 0:
            scrollback_args = ("--scrollback", str(scrollback))
        else:
            scrollback_args = ()

        return [
            *self._base_cmd(),
            "subscribe",
            "--pane-id",
            pane_id,
            "--format",
            "json",
            *scrollback_args,
            *(("--ansi",) if ansi else ()),
        ]

    def stream_events(
        self,
        *,
        event_types: Sequence[str] = (),
        pane_ids: Sequence[str] = (),
        tab_ids: Sequence[str] = (),
        no_initial_state: bool = False,
        on_process: Callable[[subprocess.Popen[str]], None] | None = None,
    ) -> Generator[ZellijEvent]:
        """Stream parsed events from `zellij events` until EOF or caller stops."""
        cmd = self.build_events_cmd(
            event_types=event_types,
            pane_ids=pane_ids,
            tab_ids=tab_ids,
            no_initial_state=no_initial_state,
        )
        try:
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        except OSError as err:
            raise ZellijError(f"Failed to start {self.zellij_bin} events: {err}", command=cmd, returncode=-1) from err

        if on_process is not None:
            on_process(proc)

        try:
            assert proc.stdout is not None
            for line in proc.stdout:
                event = parse_event_line(line)
                if event is not None:
                    yield event
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=2)

    def subscribe_pane(
        self,
        pane_id: str,
        *,
        scrollback: int | bool = False,
        ansi: bool = False,
        on_process: Callable[[subprocess.Popen[str]], None] | None = None,
    ) -> Generator[PaneRenderUpdate]:
        """Stream render updates from `zellij subscribe --pane-id <id> --format json`."""
        cmd = self.build_subscribe_cmd(pane_id, scrollback=scrollback, ansi=ansi)
        try:
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        except OSError as err:
            raise ZellijError(
                f"Failed to start {self.zellij_bin} subscribe: {err}",
                command=cmd,
                returncode=-1,
            ) from err

        if on_process is not None:
            on_process(proc)

        try:
            assert proc.stdout is not None
            for line in proc.stdout:
                update = parse_subscribe_line(line, default_pane_id=pane_id)
                if update is not None:
                    yield update
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=2)


@dataclass(frozen=True, slots=True)
class RepoBeadsContext:
    """Resolved Beads repository context for a pane working directory."""

    root: Path
    project_id: str
    prefix: str


@dataclass(frozen=True, slots=True)
class PaneBeadMention:
    """One newly observed Bead ID mention from a Zellij pane."""

    ts: int
    bead_id: str
    project_id: str
    repo_root: Path
    pane_id: str
    zellij_session: str

    def to_ndjson_record(self) -> dict[str, object]:
        return {
            "ts": self.ts,
            "id": self.bead_id,
            "agent": "zellij",
            "source": "pane",
            "zellij_session": self.zellij_session,
            "pane_id": self.pane_id,
        }


def append_pane_mentions(
    mentions: Sequence[PaneBeadMention],
    *,
    state_dir: Path | None = None,
) -> None:
    """Atomically append pane mention records grouped by `project_id`."""
    if not mentions:
        return
    grouped: dict[str, list[dict[str, object]]] = {}
    for mention in mentions:
        grouped.setdefault(mention.project_id, []).append(mention.to_ndjson_record())

    for project_id, records in grouped.items():
        append_mentions(project_id, records, base_state_dir=state_dir)


def _expand_excluded_pane_ids(pane_ids: Collection[str]) -> frozenset[str]:
    expanded: set[str] = set()
    for raw in pane_ids:
        cleaned = raw.strip()
        if not cleaned:
            continue
        expanded.add(cleaned)
        if cleaned.startswith("terminal_"):
            suffix = cleaned.removeprefix("terminal_")
            if suffix:
                expanded.add(suffix)
        elif cleaned.isdigit():
            expanded.add(f"terminal_{cleaned}")
    return frozenset(expanded)


class PaneBeadsWatcher:
    """Tracks Zellij terminal panes, resolves repo Beads prefixes, and extracts mentions."""

    def __init__(
        self,
        client: ZellijClient,
        *,
        session_name: str = "",
        state_dir: Path | None = None,
        anchor_root: Path | str | None = None,
        exclude_pane_ids: Collection[str] = (),
        on_mention: Callable[[PaneBeadMention], None] | None = None,
        on_batch: Callable[[Sequence[PaneBeadMention]], None] | None = None,
        reload_on_mention: bool = False,
        reload_socket: Path | None = None,
        reload_scope_file: Path | None = None,
        base_runtime_dir: Path | None = None,
        stop_event: threading.Event | None = None,
        clock: Callable[[], int] | None = None,
    ) -> None:
        self._client = client
        self._session_name = session_name or client.session or os.environ.get("ZELLIJ_SESSION_NAME", "")
        self._state_dir = state_dir
        if anchor_root is not None:
            resolved_anchor = find_beads_root(anchor_root)
            self._anchor_root: Path | None = (
                resolved_anchor.resolve() if resolved_anchor is not None else Path(anchor_root).resolve()
            )
        else:
            self._anchor_root = None
        self._exclude_pane_ids = _expand_excluded_pane_ids(exclude_pane_ids)
        self._on_mention = on_mention
        self._on_batch = on_batch
        self._reload_on_mention = reload_on_mention or reload_socket is not None
        self._reload_socket = reload_socket
        self._reload_scope_file = reload_scope_file
        self._base_runtime_dir = base_runtime_dir
        self._stop_event = stop_event if stop_event is not None else threading.Event()
        self._clock = clock or (lambda: int(time.time()))
        self._lock = threading.Lock()
        self._cwd_cache: dict[str, RepoBeadsContext | None] = {}
        self._pane_cwds: dict[str, str] = {}
        self._seen_mentions: set[tuple[str, str, str]] = set()
        self._subscriptions: dict[str, threading.Event] = {}
        self._pane_procs: dict[str, subprocess.Popen[str]] = {}
        self._active_procs: set[subprocess.Popen[str]] = set()

    def is_excluded_pane(self, pane_id: str) -> bool:
        """Return True if `pane_id` is excluded from watching."""
        return pane_id.strip() in self._exclude_pane_ids

    def _track_proc(self, proc: subprocess.Popen[str], *, pane_id: str | None = None) -> None:
        terminate_now = False
        with self._lock:
            if self._stop_event.is_set() or (
                pane_id is not None and (pane_id not in self._subscriptions or self._subscriptions[pane_id].is_set())
            ):
                terminate_now = True
            else:
                self._active_procs.add(proc)
                if pane_id is not None:
                    self._pane_procs[pane_id] = proc
        if terminate_now:
            with contextlib.suppress(OSError):
                proc.terminate()

    def _untrack_proc(self, proc: subprocess.Popen[str] | None, *, pane_id: str | None = None) -> None:
        if proc is None and pane_id is None:
            return
        with self._lock:
            if proc is not None:
                self._active_procs.discard(proc)
            if pane_id is not None and (proc is None or self._pane_procs.get(pane_id) is proc):
                self._pane_procs.pop(pane_id, None)

    def stop(self) -> None:
        """Stop watching and terminate any active Zellij streaming subprocesses."""
        self._stop_event.set()
        with self._lock:
            events = list(self._subscriptions.values())
            self._subscriptions.clear()
            procs = list(self._active_procs)
            self._active_procs.clear()
            self._pane_procs.clear()
        for stop_event in events:
            stop_event.set()
        for proc in procs:
            with contextlib.suppress(OSError):
                if proc.poll() is None:
                    proc.terminate()

    def resolve_cwd(self, cwd: str) -> RepoBeadsContext | None:
        """Resolve and cache Beads context for `cwd`, enforcing `anchor_root` if set."""
        normalized = cwd.strip()
        if not normalized:
            return None
        with self._lock:
            if normalized in self._cwd_cache:
                return self._cwd_cache[normalized]

        root = find_beads_root(normalized)
        ctx: RepoBeadsContext | None = None
        if root is not None and (self._anchor_root is None or root.resolve() == self._anchor_root):
            prefix = resolve_prefix(root=root)
            if prefix is not None:
                ctx = RepoBeadsContext(root=root, project_id=get_project_id(root), prefix=prefix)

        with self._lock:
            self._cwd_cache[normalized] = ctx
        return ctx

    def process_pane_text(self, pane_id: str, cwd: str, text: str) -> list[PaneBeadMention]:
        """Extract unseen repo-scoped Bead IDs from `text` and append them to the feed."""
        if self.is_excluded_pane(pane_id):
            return []
        ctx = self.resolve_cwd(cwd)
        if ctx is None or not text:
            return []

        ids = extract_bead_ids(text, ctx.prefix)
        if not ids:
            return []

        ts = self._clock()
        new_mentions: list[PaneBeadMention] = []
        with self._lock:
            for bead_id in ids:
                key = (pane_id, ctx.project_id, bead_id)
                if key in self._seen_mentions:
                    continue
                self._seen_mentions.add(key)
                new_mentions.append(
                    PaneBeadMention(
                        ts=ts,
                        bead_id=bead_id,
                        project_id=ctx.project_id,
                        repo_root=ctx.root,
                        pane_id=pane_id,
                        zellij_session=self._session_name,
                    )
                )

        if new_mentions:
            append_pane_mentions(new_mentions, state_dir=self._state_dir)
            if self._reload_on_mention:
                reload_browser(
                    ctx.root,
                    ctx.project_id,
                    session_name=self._session_name or "default",
                    base_runtime_dir=self._base_runtime_dir,
                    sock=self._reload_socket,
                    scope_file=self._reload_scope_file,
                )
            if self._on_batch is not None:
                self._on_batch(new_mentions)
            if self._on_mention is not None:
                for mention in new_mentions:
                    self._on_mention(mention)
        return new_mentions

    def scan_once(self, *, full_scrollback: bool = False) -> list[PaneBeadMention]:
        """Snapshot all active terminal panes once via `list_panes` + `dump_screen`."""
        panes = self._client.list_panes()
        discovered: list[PaneBeadMention] = []
        for pane in panes:
            if pane.is_plugin or pane.exited or self.is_excluded_pane(pane.pane_id) or pane.cwd is None or not pane.cwd:
                continue
            if self.resolve_cwd(pane.cwd) is None:
                continue
            try:
                text = self._client.dump_screen(pane_id=pane.pane_id, full=full_scrollback)
            except ZellijError:
                continue
            discovered.extend(self.process_pane_text(pane.pane_id, pane.cwd, text))
        return discovered

    def _ensure_subscription(self, pane_id: str, *, scrollback: int | bool) -> None:
        if self.is_excluded_pane(pane_id) or self._stop_event.is_set():
            return
        with self._lock:
            if pane_id in self._subscriptions or self._stop_event.is_set():
                return
            stop_event = threading.Event()
            self._subscriptions[pane_id] = stop_event

        def _worker() -> None:
            tracked_proc: subprocess.Popen[str] | None = None

            def _on_proc(proc: subprocess.Popen[str]) -> None:
                nonlocal tracked_proc
                tracked_proc = proc
                self._track_proc(proc, pane_id=pane_id)

            try:
                for update in self._client.subscribe_pane(pane_id, scrollback=scrollback, on_process=_on_proc):
                    if stop_event.is_set() or self._stop_event.is_set():
                        break
                    with self._lock:
                        cwd = self._pane_cwds.get(pane_id, "")
                    if cwd:
                        self.process_pane_text(pane_id, cwd, update.text)
            except ZellijError:
                return
            finally:
                self._untrack_proc(tracked_proc, pane_id=pane_id)
                with self._lock:
                    if self._subscriptions.get(pane_id) is stop_event:
                        self._subscriptions.pop(pane_id, None)

        thread = threading.Thread(target=_worker, name=f"zellij-sub-{pane_id}", daemon=True)
        thread.start()

    def _stop_subscription(self, pane_id: str) -> None:
        with self._lock:
            stop_event = self._subscriptions.pop(pane_id, None)
            self._pane_cwds.pop(pane_id, None)
            proc = self._pane_procs.pop(pane_id, None)
            if proc is not None:
                self._active_procs.discard(proc)
        if stop_event is not None:
            stop_event.set()
        if proc is not None:
            with contextlib.suppress(OSError):
                if proc.poll() is None:
                    proc.terminate()

    def _register_pane(self, pane: PaneSummary, *, scrollback: int | bool) -> None:
        if pane.is_plugin or pane.exited or self.is_excluded_pane(pane.pane_id):
            return
        if pane.cwd is not None and pane.cwd:
            if self._anchor_root is not None and self.resolve_cwd(pane.cwd) is None:
                return
            with self._lock:
                self._pane_cwds[pane.pane_id] = pane.cwd
            self._ensure_subscription(pane.pane_id, scrollback=scrollback)
        elif self._anchor_root is None:
            self._ensure_subscription(pane.pane_id, scrollback=scrollback)

    def _handle_pane_cwd(self, pane_id: str, cwd: str | None, *, scrollback: int | bool) -> None:
        if self.is_excluded_pane(pane_id):
            return
        if cwd is not None and cwd:
            if self._anchor_root is not None and self.resolve_cwd(cwd) is None:
                self._stop_subscription(pane_id)
                return
            with self._lock:
                self._pane_cwds[pane_id] = cwd
            self._ensure_subscription(pane_id, scrollback=scrollback)
        elif self._anchor_root is None:
            self._ensure_subscription(pane_id, scrollback=scrollback)

    def _handle_event(self, event: ZellijEvent, *, scrollback: int | bool) -> bool:
        if isinstance(event, InitialStateEvent):
            for pane in event.panes:
                self._register_pane(pane, scrollback=scrollback)
        elif isinstance(event, PaneOpenedEvent):
            if not event.is_plugin:
                self._handle_pane_cwd(event.pane_id, event.cwd, scrollback=scrollback)
        elif isinstance(event, PaneCwdChangedEvent):
            self._handle_pane_cwd(event.pane_id, event.cwd, scrollback=scrollback)
        elif isinstance(event, (PaneClosedEvent, PaneExitedEvent)):
            self._stop_subscription(event.pane_id)
        elif isinstance(event, SessionEndingEvent):
            return False
        return True

    def watch(self, *, scrollback: int | bool = False) -> None:
        """Continuously watch Zellij pane events and live render streams."""
        events_proc: subprocess.Popen[str] | None = None

        def _on_events_proc(proc: subprocess.Popen[str]) -> None:
            nonlocal events_proc
            events_proc = proc
            self._track_proc(proc)

        try:
            if self._stop_event.is_set():
                return
            for pane in self._client.list_panes():
                if self._stop_event.is_set():
                    return
                self._register_pane(pane, scrollback=scrollback)

            for event in self._client.stream_events(event_types=DEFAULT_EVENT_TYPES, on_process=_on_events_proc):
                if self._stop_event.is_set() or not self._handle_event(event, scrollback=scrollback):
                    break
        finally:
            self._untrack_proc(events_proc)
            self.stop()
