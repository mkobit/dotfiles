from __future__ import annotations

import io
import json
import os
import socket
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from termbud.hooks.beads import owners_path, socket_path
from termbud.lib.beads import mentions_path
from termbud.lib.zellij import (
    InitialStateEvent,
    PaneBeadsWatcher,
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
from termbud.main import app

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

    monkeypatch.setattr("termbud.lib.zellij.subprocess.run", fake_run)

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

    monkeypatch.setattr("termbud.lib.zellij.subprocess.run", fake_run)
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

    monkeypatch.setattr("termbud.lib.zellij.subprocess.Popen", fake_popen)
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

    feed_file = mentions_path("proj-abc", base_state_dir=state_dir)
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
    feed_file = mentions_path("proj-live", base_state_dir=state_dir)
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


def _init_git_repo_with_worktree(
    tmp_path: Path, *, prefix: str = "demo", project_id: str = "proj-wt"
) -> tuple[Path, Path]:
    repo = _make_beads_repo(tmp_path, name="main-repo", prefix=prefix, project_id=project_id)
    git_env = {
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.com",
        "PATH": os.environ.get("PATH", ""),
    }
    subprocess.run(["git", "init", "-b", "main"], cwd=repo, env=git_env, check=True, capture_output=True)
    (repo / "README.md").write_text("hello\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], cwd=repo, env=git_env, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "Initial commit"], cwd=repo, env=git_env, check=True, capture_output=True)
    worktree = tmp_path / "feature-wt"
    subprocess.run(
        ["git", "worktree", "add", "-b", "feature", str(worktree), "main"],
        cwd=repo,
        env=git_env,
        check=True,
        capture_output=True,
    )
    return repo, worktree


def _start_unix_reload_server(sock_path: Path) -> tuple[list[str], threading.Thread]:
    received: list[str] = []
    ready = threading.Event()
    sock_path.parent.mkdir(parents=True, exist_ok=True)
    if sock_path.exists():
        sock_path.unlink()

    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(str(sock_path))
    server.listen(5)
    server.settimeout(2.0)

    def _serve() -> None:
        ready.set()
        try:
            conn, _ = server.accept()
            with conn:
                data = conn.recv(4096).decode("utf-8", errors="replace")
                body = data.split("\r\n\r\n", 1)[1] if "\r\n\r\n" in data else ""
                received.append(body)
                conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n")
        except OSError:
            pass
        finally:
            server.close()

    thread = threading.Thread(target=_serve, daemon=True)
    thread.start()
    ready.wait(timeout=1.0)
    return received, thread


def test_pane_beads_watcher_anchors_to_repo_and_worktrees(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo_a, worktree_a = _init_git_repo_with_worktree(tmp_path, prefix="alpha", project_id="proj-alpha")
    repo_b = _make_beads_repo(tmp_path, name="other-repo", prefix="beta", project_id="proj-beta")
    state_dir = tmp_path / "state"

    dumped_panes: list[str] = []

    def fake_dump(_self: ZellijClient, *, pane_id: str | None = None, **_kw: Any) -> str:
        assert pane_id is not None
        dumped_panes.append(pane_id)
        if pane_id == "terminal_1":
            return "Working on alpha-1a2"
        if pane_id == "terminal_2":
            return "In worktree for alpha-3b4.1"
        return "Other repo beta-9z9"

    client = ZellijClient(session="work")
    monkeypatch.setattr(
        ZellijClient,
        "list_panes",
        lambda _self, **_kw: [
            PaneSummary(pane_id="terminal_1", cwd=str(repo_a)),
            PaneSummary(pane_id="terminal_2", cwd=str(worktree_a)),
            PaneSummary(pane_id="terminal_3", cwd=str(repo_b)),
        ],
    )
    monkeypatch.setattr(ZellijClient, "dump_screen", fake_dump)

    watcher = PaneBeadsWatcher(
        client,
        state_dir=state_dir,
        anchor_root=worktree_a,
        clock=lambda: 1700000200,
    )
    mentions = watcher.scan_once()
    assert [m.bead_id for m in mentions] == ["alpha-1a2", "alpha-3b4.1"]
    assert dumped_panes == ["terminal_1", "terminal_2"]
    assert mentions_path("proj-alpha", base_state_dir=state_dir).exists()
    assert not mentions_path("proj-beta", base_state_dir=state_dir).exists()


def test_pane_beads_watcher_excludes_browser_pane_formats(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo = _make_beads_repo(tmp_path, prefix="demo", project_id="proj-excl")
    state_dir = tmp_path / "state"
    dumped: list[str] = []

    client = ZellijClient(session="work")
    monkeypatch.setattr(
        ZellijClient,
        "list_panes",
        lambda _self, **_kw: [
            PaneSummary(pane_id="terminal_4", cwd=str(repo)),
            PaneSummary(pane_id="7", cwd=str(repo)),
            PaneSummary(pane_id="terminal_9", cwd=str(repo)),
        ],
    )

    def fake_dump(_self: ZellijClient, *, pane_id: str | None = None, **_kw: Any) -> str:
        assert pane_id is not None
        dumped.append(pane_id)
        return "See demo-1aa"

    monkeypatch.setattr(ZellijClient, "dump_screen", fake_dump)

    # Numeric "4" excludes "terminal_4" and "terminal_7" excludes "7".
    watcher = PaneBeadsWatcher(
        client,
        state_dir=state_dir,
        anchor_root=repo,
        exclude_pane_ids=("4", "terminal_7"),
        clock=lambda: 1700000300,
    )
    mentions = watcher.scan_once()
    assert dumped == ["terminal_9"]
    assert [(m.pane_id, m.bead_id) for m in mentions] == [("terminal_9", "demo-1aa")]
    assert watcher.process_pane_text("terminal_4", str(repo), "demo-2bb") == []
    assert watcher.process_pane_text("7", str(repo), "demo-3cc") == []


def test_pane_beads_watcher_triggers_fzf_reload_on_new_mentions(
    tmp_path: Path,
    socket_dir: Path,
) -> None:
    repo = _make_beads_repo(tmp_path, prefix="demo", project_id="proj-rel")
    state_dir = tmp_path / "state"
    sock = socket_path("work", "proj-rel", base_runtime_dir=socket_dir)
    received, srv_thread = _start_unix_reload_server(sock)

    watcher = PaneBeadsWatcher(
        ZellijClient(session="work"),
        state_dir=state_dir,
        anchor_root=repo,
        reload_on_mention=True,
        base_runtime_dir=socket_dir,
        clock=lambda: 1700000400,
    )
    first = watcher.process_pane_text("terminal_2", str(repo), "Checking demo-5xy and demo-6yz")
    srv_thread.join(timeout=2.0)

    assert [m.bead_id for m in first] == ["demo-5xy", "demo-6yz"]
    assert len(received) == 1
    assert received[0].startswith("reload(")
    assert "beads _list" in received[0]
    assert not owners_path(sock).exists()

    # Duplicate mentions do not write or trigger another reload.
    assert watcher.process_pane_text("terminal_2", str(repo), "Checking demo-5xy") == []


def test_pane_beads_watcher_stop_terminates_active_streams(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo = _make_beads_repo(tmp_path, prefix="demo", project_id="proj-stop")
    state_dir = tmp_path / "state"
    started = threading.Event()
    unblock = threading.Event()

    class _BlockingProc:
        def __init__(self) -> None:
            self.terminated = False
            self._rc: int | None = None

        def poll(self) -> int | None:
            return self._rc

        def terminate(self) -> None:
            self.terminated = True
            self._rc = 0
            unblock.set()

    fake_proc = _BlockingProc()

    def fake_events(_self: ZellijClient, *, on_process: Any = None, **_kw: Any) -> Any:
        if on_process is not None:
            on_process(fake_proc)
        started.set()
        unblock.wait(timeout=2.0)
        return iter(())

    client = ZellijClient(session="work")
    monkeypatch.setattr(ZellijClient, "list_panes", lambda _self, **_kw: [])
    monkeypatch.setattr(ZellijClient, "stream_events", fake_events)

    watcher = PaneBeadsWatcher(client, state_dir=state_dir, anchor_root=repo)
    thread = threading.Thread(target=watcher.watch, daemon=True)
    thread.start()
    assert started.wait(timeout=1.5)

    watcher.stop()
    thread.join(timeout=2.0)
    assert not thread.is_alive()
    assert fake_proc.terminated is True


def test_watch_panes_cli_cwd_anchoring_and_exclude(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo_a = _make_beads_repo(tmp_path, name="repo-a", prefix="alpha", project_id="proj-a")
    repo_b = _make_beads_repo(tmp_path, name="repo-b", prefix="beta", project_id="proj-b")
    plain = tmp_path / "plain"
    plain.mkdir()
    state_dir = tmp_path / "state"

    bad = runner.invoke(app, ["beads", "watch-panes", "--session", "ci", "--once", "--cwd", str(plain)])
    assert bad.exit_code == 1
    assert "not in a Beads repository" in bad.stderr

    monkeypatch.setattr(
        ZellijClient,
        "list_panes",
        lambda _self, **_kw: [
            PaneSummary(pane_id="terminal_1", cwd=str(repo_a)),
            PaneSummary(pane_id="terminal_2", cwd=str(repo_a)),
            PaneSummary(pane_id="terminal_3", cwd=str(repo_b)),
        ],
    )
    monkeypatch.setattr(
        ZellijClient,
        "dump_screen",
        lambda _self, *, pane_id=None, **_kw: "alpha-11a" if pane_id != "terminal_3" else "beta-22b",
    )

    result = runner.invoke(
        app,
        [
            "beads",
            "watch-panes",
            "--session",
            "ci",
            "--once",
            "--cwd",
            str(repo_a),
            "--exclude-pane-id",
            "terminal_1",
            "--no-reload",
            "--json",
            "--state-dir",
            str(state_dir),
        ],
    )
    assert result.exit_code == 0, result.stderr
    records = [json.loads(line) for line in result.stdout.splitlines() if line.strip()]
    assert len(records) == 1
    assert records[0]["id"] == "alpha-11a"
    assert records[0]["pane_id"] == "terminal_2"
