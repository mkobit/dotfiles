from __future__ import annotations

import json
import subprocess
from collections.abc import Callable, Generator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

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
