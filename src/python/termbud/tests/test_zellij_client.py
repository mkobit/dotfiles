from __future__ import annotations

import io
import json
import subprocess
import time
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from termbud.beads_watch import PaneBeadsWatcher, mentions_feed_path
from termbud.main import app
from termbud.zellij_client import (
    InitialStateEvent,
    PaneClosedEvent,
    PaneCommandChangedEvent,
    PaneCwdChangedEvent,
    PaneExitedEvent,
    PaneFocusedEvent,
    PaneOpenedEvent,
    PaneRenderUpdate,
    PaneSummary,
    SessionEndingEvent,
    TabFocusedEvent,
    UnknownZellijEvent,
    ZellijClient,
    ZellijError,
    parse_event_line,
    parse_panes_json,
    parse_subscribe_line,
)

runner = CliRunner()


class _FakePopen:
    def __init__(self, lines: list[str]) -> None:
        self.stdout = io.StringIO("".join(lines))
        self.stderr = io.StringIO("")
        self.terminated = False
        self.killed = False
        self._returncode: int | None = None

    def poll(self) -> int | None:
        return self._returncode

    def terminate(self) -> None:
        self.terminated = True
        self._returncode = 0

    def kill(self) -> None:
        self.killed = True
        self._returncode = -9

    def wait(self, timeout: float | None = None) -> int:
        self._returncode = 0 if self._returncode is None else self._returncode
        return self._returncode


# --- Event parsing ---


def test_parse_event_line_all_known_types() -> None:
    opened = parse_event_line(
        json.dumps(
            {
                "event": "pane_opened",
                "pane_id": "terminal_4",
                "tab_id": "tab_1",
                "title": "shell",
                "cwd": "/repo",
                "is_floating": True,
                "is_plugin": False,
            }
        )
    )
    assert isinstance(opened, PaneOpenedEvent)
    assert opened.pane_id == "terminal_4"
    assert opened.cwd == "/repo"
    assert opened.is_floating is True

    closed = parse_event_line(json.dumps({"type": "pane_closed", "payload": {"id": "terminal_4"}}))
    assert isinstance(closed, PaneClosedEvent)
    assert closed.pane_id == "terminal_4"

    focused = parse_event_line(json.dumps({"event": "pane_focused", "pane_id": "terminal_2", "tab_id": "tab_1"}))
    assert isinstance(focused, PaneFocusedEvent)
    assert focused.pane_id == "terminal_2"

    exited = parse_event_line(json.dumps({"event": "pane_exited", "pane_id": "terminal_2", "exit_status": 0}))
    assert isinstance(exited, PaneExitedEvent)
    assert exited.exit_status == 0

    cwd_changed = parse_event_line(
        json.dumps({"event": "pane_cwd_changed", "pane_id": "terminal_2", "cwd": "/repo/sub"})
    )
    assert isinstance(cwd_changed, PaneCwdChangedEvent)
    assert cwd_changed.cwd == "/repo/sub"

    cmd_changed = parse_event_line(
        json.dumps(
            {
                "event": "pane_command_changed",
                "pane_id": "terminal_2",
                "command": ["git", "status"],
                "is_foreground": True,
            }
        )
    )
    assert isinstance(cmd_changed, PaneCommandChangedEvent)
    assert cmd_changed.command == ("git", "status")

    tab_focused = parse_event_line(
        json.dumps({"event": "tab_focused", "tab_id": "tab_2", "tab_name": "dev", "position": 1})
    )
    assert isinstance(tab_focused, TabFocusedEvent)
    assert tab_focused.tab_name == "dev"
    assert tab_focused.position == 1

    ending = parse_event_line(json.dumps({"event": "session_ending"}))
    assert isinstance(ending, SessionEndingEvent)

    init_state = parse_event_line(
        json.dumps(
            {
                "event": "initial_state",
                "panes": [{"pane_id": "terminal_1", "cwd": "/repo", "focused": True}],
            }
        )
    )
    assert isinstance(init_state, InitialStateEvent)
    assert len(init_state.panes) == 1
    assert init_state.panes[0].pane_id == "terminal_1"
    assert init_state.panes[0].is_focused is True


def test_parse_event_line_handles_unknown_and_malformed() -> None:
    assert parse_event_line("") is None
    assert parse_event_line("   \n") is None
    assert parse_event_line("not json") is None
    assert parse_event_line("[]") is None

    unknown = parse_event_line(json.dumps({"event": "future_event", "foo": "bar"}))
    assert isinstance(unknown, UnknownZellijEvent)
    assert unknown.event_type == "future_event"


# --- Subscribe & list-panes parsing ---


def test_parse_subscribe_line_variants() -> None:
    update = parse_subscribe_line(
        json.dumps({"pane_id": "terminal_3", "viewport": ["working on dotfiles-8jv.4", "done"]})
    )
    assert update is not None
    assert update.pane_id == "terminal_3"
    assert update.is_scrollback is False
    assert "dotfiles-8jv.4" in update.text

    sb_update = parse_subscribe_line(
        json.dumps({"scrollback": ["line 1", "line 2"]}),
        default_pane_id="terminal_9",
    )
    assert sb_update is not None
    assert sb_update.pane_id == "terminal_9"
    assert sb_update.is_scrollback is True
    assert sb_update.lines == ("line 1", "line 2")

    raw_fallback = parse_subscribe_line("plain text dotfiles-6hr\n", default_pane_id="terminal_5")
    assert raw_fallback is not None
    assert raw_fallback.text == "plain text dotfiles-6hr"
    assert parse_subscribe_line("  \n") is None


def test_parse_panes_json_list_and_object() -> None:
    panes = parse_panes_json(
        json.dumps(
            [
                {"id": "terminal_1", "title": "zsh", "cwd": "/repo", "is_focused": True},
                {"id": "plugin_2", "title": "zjstatus", "is_plugin": True},
            ]
        )
    )
    assert len(panes) == 2
    assert panes[0].pane_id == "terminal_1"
    assert panes[0].is_plugin is False
    assert panes[1].is_plugin is True

    wrapped = parse_panes_json(json.dumps({"panes": [{"pane_id": "terminal_7", "cwd": "/tmp"}]}))
    assert [p.pane_id for p in wrapped] == ["terminal_7"]

    with pytest.raises(ZellijError):
        parse_panes_json("{bad json")


# --- ZellijClient actions & streaming ---


def test_zellij_client_actions_build_expected_commands(monkeypatch: pytest.MonkeyPatch) -> None:
    recorded: list[list[str]] = []

    def fake_run(cmd: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        recorded.append(cmd)
        if "list-panes" in cmd:
            return subprocess.CompletedProcess(
                cmd, 0, stdout=json.dumps([{"pane_id": "terminal_1", "cwd": "/repo"}]), stderr=""
            )
        if "new-pane" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="terminal_42\n", stderr="")
        if "dump-screen" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="screen text\n", stderr="")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr("termbud.zellij_client.subprocess.run", fake_run)

    client = ZellijClient(session="dev")
    created = client.new_pane(
        ["termbud", "beads", "show", "dotfiles-8jv.4"],
        floating=True,
        no_focus=True,
        close_on_exit=True,
        cwd="/repo",
        name="Beads",
        width="80%",
        height="80%",
        pinned=True,
    )
    assert created == "terminal_42"
    assert recorded[-1] == [
        "zellij",
        "--session",
        "dev",
        "action",
        "new-pane",
        "--floating",
        "--no-focus",
        "--close-on-exit",
        "--cwd",
        "/repo",
        "--name",
        "Beads",
        "--width",
        "80%",
        "--height",
        "80%",
        "--pinned",
        "true",
        "--",
        "termbud",
        "beads",
        "show",
        "dotfiles-8jv.4",
    ]

    client.close_pane("terminal_42")
    assert recorded[-1] == ["zellij", "--session", "dev", "action", "close-pane", "--pane-id", "terminal_42"]

    client.focus_pane_id("terminal_1")
    assert recorded[-1] == ["zellij", "--session", "dev", "action", "focus-pane-id", "terminal_1"]

    panes = client.list_panes()
    assert len(panes) == 1
    assert panes[0].pane_id == "terminal_1"

    screen = client.dump_screen(pane_id="terminal_1", full=True, ansi=True)
    assert screen == "screen text\n"
    assert recorded[-1] == [
        "zellij",
        "--session",
        "dev",
        "action",
        "dump-screen",
        "--pane-id",
        "terminal_1",
        "--full",
        "--ansi",
    ]


def test_zellij_client_raises_on_nonzero_exit(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_run(cmd: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="no active session")

    monkeypatch.setattr("termbud.zellij_client.subprocess.run", fake_run)
    client = ZellijClient()
    with pytest.raises(ZellijError, match="no active session"):
        client.close_pane("terminal_99")


def test_stream_events_and_subscribe_terminate_on_early_stop(monkeypatch: pytest.MonkeyPatch) -> None:
    created_procs: list[_FakePopen] = []

    def fake_popen(cmd: list[str], **_kwargs: Any) -> _FakePopen:
        if "events" in cmd:
            proc = _FakePopen(
                [
                    json.dumps({"event": "pane_opened", "pane_id": "terminal_1", "cwd": "/repo"}) + "\n",
                    json.dumps({"event": "session_ending"}) + "\n",
                ]
            )
        else:
            proc = _FakePopen(
                [
                    json.dumps({"pane_id": "terminal_1", "viewport": ["dotfiles-8jv.1"]}) + "\n",
                    json.dumps({"pane_id": "terminal_1", "viewport": ["dotfiles-8jv.4"]}) + "\n",
                ]
            )
        created_procs.append(proc)
        return proc

    monkeypatch.setattr("termbud.zellij_client.subprocess.Popen", fake_popen)
    client = ZellijClient()

    stream = client.stream_events(event_types=("pane_opened", "session_ending"))
    first_event = next(stream)
    assert isinstance(first_event, PaneOpenedEvent)
    stream.close()
    assert created_procs[0].terminated is True

    sub = client.subscribe_pane("terminal_1", scrollback=50)
    first_frame = next(sub)
    assert first_frame.text == "dotfiles-8jv.1"
    sub.close()
    assert created_procs[1].terminated is True


# --- PaneBeadsWatcher & watch-panes CLI ---


def _make_beads_repo(tmp_path: Path, *, name: str = "repo", prefix: str = "demo", project_id: str = "proj-1") -> Path:
    repo = tmp_path / name
    beads = repo / ".beads"
    beads.mkdir(parents=True)
    (beads / "config.yaml").write_text(f"issue-prefix: {prefix}\n", encoding="utf-8")
    (beads / "metadata.json").write_text(
        json.dumps({"project_id": project_id, "dolt_database": prefix}),
        encoding="utf-8",
    )
    return repo


def test_pane_beads_watcher_scan_once_extracts_and_deduplicates(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo = _make_beads_repo(tmp_path, prefix="demo", project_id="proj-abc")
    other_dir = tmp_path / "no-beads"
    other_dir.mkdir()
    state_dir = tmp_path / "state"

    client = ZellijClient(session="work")
    monkeypatch.setattr(
        ZellijClient,
        "list_panes",
        lambda _self, **_kw: [
            PaneSummary(pane_id="terminal_1", cwd=str(repo)),
            PaneSummary(pane_id="terminal_2", cwd=str(other_dir)),
            PaneSummary(pane_id="plugin_1", cwd=str(repo), is_plugin=True),
            PaneSummary(pane_id="terminal_3", cwd=str(repo), exited=True),
        ],
    )
    monkeypatch.setattr(
        ZellijClient,
        "dump_screen",
        lambda _self, **_kw: "Fixed demo-a1b and demo-c2d.3 (duplicate demo-a1b, ignore src/demo-x9y)",
    )

    watcher = PaneBeadsWatcher(client, state_dir=state_dir, clock=lambda: 1700000000)
    first_run = watcher.scan_once()
    assert [m.bead_id for m in first_run] == ["demo-a1b", "demo-c2d.3"]

    # Second scan of unchanged pane text produces no duplicate feed writes.
    assert watcher.scan_once() == []

    feed_file = mentions_feed_path("proj-abc", state_dir=state_dir)
    records = [json.loads(line) for line in feed_file.read_text(encoding="utf-8").splitlines()]
    assert records == [
        {
            "ts": 1700000000,
            "id": "demo-a1b",
            "agent": "zellij",
            "source": "pane",
            "zellij_session": "work",
            "pane_id": "terminal_1",
        },
        {
            "ts": 1700000000,
            "id": "demo-c2d.3",
            "agent": "zellij",
            "source": "pane",
            "zellij_session": "work",
            "pane_id": "terminal_1",
        },
    ]


def test_pane_beads_watcher_live_watch_handles_events_and_streams(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo = _make_beads_repo(tmp_path, prefix="demo", project_id="proj-live")
    state_dir = tmp_path / "state"
    seen: list[str] = []

    client = ZellijClient(session="live")
    monkeypatch.setattr(ZellijClient, "list_panes", lambda _self, **_kw: [])

    def fake_subscribe(_self: ZellijClient, pane_id: str, **_kw: Any) -> list[PaneRenderUpdate]:
        return [PaneRenderUpdate(pane_id=pane_id, lines=("Inspecting demo-9zz.1 now",))]

    def fake_events(_self: ZellijClient, **_kw: Any) -> list[Any]:
        return [
            PaneOpenedEvent(pane_id="terminal_5", cwd=str(repo)),
            PaneCwdChangedEvent(pane_id="terminal_5", cwd=str(repo)),
            PaneClosedEvent(pane_id="terminal_5"),
            SessionEndingEvent(),
        ]

    monkeypatch.setattr(ZellijClient, "subscribe_pane", fake_subscribe)
    monkeypatch.setattr(ZellijClient, "stream_events", fake_events)

    watcher = PaneBeadsWatcher(
        client,
        state_dir=state_dir,
        on_mention=lambda m: seen.append(m.bead_id),
        clock=lambda: 1700000100,
    )
    watcher.watch()

    # Wait briefly for the background subscription thread to flush.
    feed_file = mentions_feed_path("proj-live", state_dir=state_dir)
    for _ in range(50):
        if feed_file.exists():
            break
        time.sleep(0.01)

    assert feed_file.exists()
    records = [json.loads(line) for line in feed_file.read_text(encoding="utf-8").splitlines()]
    assert [r["id"] for r in records] == ["demo-9zz.1"]
    assert seen == ["demo-9zz.1"]


def test_watch_panes_cli_requires_zellij_or_session(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ZELLIJ", raising=False)
    result = runner.invoke(app, ["beads", "watch-panes", "--once"])
    assert result.exit_code == 1
    assert "Zellij session" in result.stderr


def test_watch_panes_cli_once_json_output(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _make_beads_repo(tmp_path, prefix="demo", project_id="proj-cli")
    state_dir = tmp_path / "state"

    monkeypatch.setattr(
        ZellijClient,
        "list_panes",
        lambda _self, **_kw: [PaneSummary(pane_id="terminal_8", cwd=str(repo))],
    )
    monkeypatch.setattr(
        ZellijClient,
        "dump_screen",
        lambda _self, **_kw: "Opened demo-7ab",
    )

    result = runner.invoke(
        app,
        ["beads", "watch-panes", "--session", "ci", "--once", "--json", "--state-dir", str(state_dir)],
    )
    assert result.exit_code == 0, result.stderr
    lines = [json.loads(line) for line in result.stdout.splitlines() if line.strip()]
    assert len(lines) == 1
    assert lines[0]["id"] == "demo-7ab"
    assert lines[0]["pane_id"] == "terminal_8"
    assert lines[0]["zellij_session"] == "ci"
