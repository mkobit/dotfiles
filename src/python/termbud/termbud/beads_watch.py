from __future__ import annotations

import json
import os
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from termbud.beads import extract_bead_ids, find_beads_root, get_project_id, resolve_prefix
from termbud.zellij_client import (
    DEFAULT_EVENT_TYPES,
    InitialStateEvent,
    PaneClosedEvent,
    PaneCwdChangedEvent,
    PaneExitedEvent,
    PaneOpenedEvent,
    PaneSummary,
    SessionEndingEvent,
    ZellijClient,
    ZellijError,
)


def default_mentions_dir() -> Path:
    """Return `$XDG_STATE_HOME/termbud/beads` (matching the hook collector feed)."""
    xdg_state = os.environ.get("XDG_STATE_HOME", "").strip()
    base = Path(xdg_state) if xdg_state else Path.home() / ".local" / "state"
    return base / "termbud" / "beads"


def mentions_feed_path(project_id: str, *, state_dir: Path | None = None) -> Path:
    """Return the NDJSON mentions feed path for `project_id`."""
    base = state_dir if state_dir is not None else default_mentions_dir()
    return base / f"{project_id}.jsonl"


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


def append_mentions(
    mentions: list[PaneBeadMention],
    *,
    state_dir: Path | None = None,
) -> None:
    """Atomically append NDJSON mention records grouped by project_id."""
    if not mentions:
        return
    grouped: dict[str, list[str]] = {}
    for mention in mentions:
        line = json.dumps(mention.to_ndjson_record(), separators=(",", ":")) + "\n"
        grouped.setdefault(mention.project_id, []).append(line)

    for project_id, lines in grouped.items():
        path = mentions_feed_path(project_id, state_dir=state_dir)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = "".join(lines).encode("utf-8")
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        try:
            os.write(fd, payload)
        finally:
            os.close(fd)


class PaneBeadsWatcher:
    """Tracks Zellij terminal panes, resolves repo Beads prefixes, and extracts mentions."""

    def __init__(
        self,
        client: ZellijClient,
        *,
        session_name: str = "",
        state_dir: Path | None = None,
        on_mention: Callable[[PaneBeadMention], None] | None = None,
        clock: Callable[[], int] | None = None,
    ) -> None:
        self._client = client
        self._session_name = session_name or client.session or os.environ.get("ZELLIJ_SESSION_NAME", "")
        self._state_dir = state_dir
        self._on_mention = on_mention
        self._clock = clock or (lambda: int(time.time()))
        self._lock = threading.Lock()
        self._cwd_cache: dict[str, RepoBeadsContext | None] = {}
        self._pane_cwds: dict[str, str] = {}
        self._seen_mentions: set[tuple[str, str, str]] = set()
        self._subscriptions: dict[str, threading.Event] = {}

    def resolve_cwd(self, cwd: str) -> RepoBeadsContext | None:
        """Resolve and cache Beads context for `cwd`."""
        normalized = cwd.strip()
        if not normalized:
            return None
        with self._lock:
            if normalized in self._cwd_cache:
                return self._cwd_cache[normalized]

        root = find_beads_root(normalized)
        ctx: RepoBeadsContext | None = None
        if root is not None:
            prefix = resolve_prefix(root=root)
            if prefix is not None:
                ctx = RepoBeadsContext(root=root, project_id=get_project_id(root), prefix=prefix)

        with self._lock:
            self._cwd_cache[normalized] = ctx
        return ctx

    def process_pane_text(self, pane_id: str, cwd: str, text: str) -> list[PaneBeadMention]:
        """Extract unseen repo-scoped Bead IDs from `text` and append them to the feed."""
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
            append_mentions(new_mentions, state_dir=self._state_dir)
            if self._on_mention is not None:
                for mention in new_mentions:
                    self._on_mention(mention)
        return new_mentions

    def scan_once(self, *, full_scrollback: bool = False) -> list[PaneBeadMention]:
        """Snapshot all active terminal panes once via `list_panes` + `dump_screen`."""
        panes = self._client.list_panes()
        discovered: list[PaneBeadMention] = []
        for pane in panes:
            if pane.is_plugin or pane.exited or pane.cwd is None or not pane.cwd:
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
        with self._lock:
            if pane_id in self._subscriptions:
                return
            stop_event = threading.Event()
            self._subscriptions[pane_id] = stop_event

        def _worker() -> None:
            try:
                for update in self._client.subscribe_pane(pane_id, scrollback=scrollback):
                    if stop_event.is_set():
                        break
                    with self._lock:
                        cwd = self._pane_cwds.get(pane_id, "")
                    if cwd:
                        self.process_pane_text(pane_id, cwd, update.text)
            except ZellijError:
                return
            finally:
                with self._lock:
                    self._subscriptions.pop(pane_id, None)

        thread = threading.Thread(target=_worker, name=f"zellij-sub-{pane_id}", daemon=True)
        thread.start()

    def _stop_subscription(self, pane_id: str) -> None:
        with self._lock:
            stop_event = self._subscriptions.pop(pane_id, None)
            self._pane_cwds.pop(pane_id, None)
        if stop_event is not None:
            stop_event.set()

    def _register_pane(self, pane: PaneSummary, *, scrollback: int | bool) -> None:
        if pane.is_plugin or pane.exited:
            return
        with self._lock:
            if pane.cwd is not None and pane.cwd:
                self._pane_cwds[pane.pane_id] = pane.cwd
        self._ensure_subscription(pane.pane_id, scrollback=scrollback)

    def watch(self, *, scrollback: int | bool = False) -> None:
        """Continuously watch Zellij pane events and live render streams."""
        try:
            for pane in self._client.list_panes():
                self._register_pane(pane, scrollback=scrollback)

            for event in self._client.stream_events(event_types=DEFAULT_EVENT_TYPES):
                if isinstance(event, InitialStateEvent):
                    for pane in event.panes:
                        self._register_pane(pane, scrollback=scrollback)
                elif isinstance(event, PaneOpenedEvent):
                    if not event.is_plugin:
                        with self._lock:
                            if event.cwd is not None and event.cwd:
                                self._pane_cwds[event.pane_id] = event.cwd
                        self._ensure_subscription(event.pane_id, scrollback=scrollback)
                elif isinstance(event, PaneCwdChangedEvent):
                    with self._lock:
                        self._pane_cwds[event.pane_id] = event.cwd
                    self._ensure_subscription(event.pane_id, scrollback=scrollback)
                elif isinstance(event, (PaneClosedEvent, PaneExitedEvent)):
                    self._stop_subscription(event.pane_id)
                elif isinstance(event, SessionEndingEvent):
                    break
        finally:
            with self._lock:
                events = list(self._subscriptions.values())
                self._subscriptions.clear()
            for stop_event in events:
                stop_event.set()
