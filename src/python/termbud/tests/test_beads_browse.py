from __future__ import annotations

import json
import re
import socket
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from termbud.cli.beads import (
    _start_owner_watchdog,
    build_fzf_command,
    cycle_scope,
    format_relative_age,
    handle_stay_open_esc,
    is_pane_floating,
    render_browse_lines,
    run_browse,
    toggle_beads_drawer,
)
from termbud.hooks.beads import owners_path, socket_path
from termbud.lib.beads import append_mentions
from termbud.lib.zellij import PaneSummary, ZellijError
from termbud.main import app

runner = CliRunner()


def _make_beads_repo(tmp_path: Path, *, project_id: str = "proj-browse") -> Path:
    repo = tmp_path / "repo"
    (repo / ".beads").mkdir(parents=True)
    (repo / ".beads" / "config.yaml").write_text('issue-prefix: "dotfiles"\n', encoding="utf-8")
    (repo / ".beads" / "metadata.json").write_text(
        json.dumps({"project_id": project_id, "dolt_database": "dotfiles"}),
        encoding="utf-8",
    )
    return repo


def test_format_relative_age():
    assert format_relative_age(95.0, now=100.0) == "5s"
    assert format_relative_age(100.0, now=400.0) == "5m"
    assert format_relative_age(100.0, now=7300.0) == "2h"
    assert format_relative_age(0.0, now=172800.0) == "2d"


def test_cycle_scope_rotates_and_persists(tmp_path: Path):
    scope_file = tmp_path / "scope"
    assert cycle_scope(scope_file, "session") == "repo"
    assert cycle_scope(scope_file, "session") == "ready"
    assert cycle_scope(scope_file, "session") == "session"


def test_render_browse_lines_enriches_and_prunes_false_positives(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    repo = _make_beads_repo(tmp_path)
    state = tmp_path / "state"
    append_mentions(
        "proj-browse",
        [
            {"ts": 900.0, "id": "dotfiles-8jv.1", "agent": "claude", "source": "prompt", "zellij_session": "dev"},
            {"ts": 950.0, "id": "dotfiles-fake", "agent": "agy", "source": "tool", "zellij_session": "dev"},
        ],
        base_state_dir=state,
    )

    monkeypatch.setattr("termbud.cli.beads.resolve_bd_cmd", lambda _r: ["bd"])

    def fake_run(cmd, **_kwargs):
        assert cmd == ["bd", "-C", str(repo), "show", "--short", "dotfiles-fake", "dotfiles-8jv.1"]
        return SimpleNamespace(
            returncode=0,
            stdout=(
                "◐ dotfiles-8jv.1 P2 Add shared Beads prefix resolver\n"
                "Issue dotfiles-fake not found\n"
                "Hint: this ID may have never existed\n"
            ),
        )

    monkeypatch.setattr("termbud.cli.beads.subprocess.run", fake_run)
    lines = render_browse_lines(repo, scope="session", session_name="dev", base_state_dir=state, now=1000.0)
    assert len(lines) == 1
    issue_id, display = lines[0].split("\t", 1)
    assert issue_id == "dotfiles-8jv.1"
    assert "Add shared Beads prefix resolver" in display
    assert "[1m claude]" in display


def test_render_browse_lines_ready_scope(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    repo = _make_beads_repo(tmp_path)
    monkeypatch.setattr("termbud.cli.beads.resolve_bd_cmd", lambda _r: ["bd"])
    monkeypatch.setattr(
        "termbud.cli.beads.subprocess.run",
        lambda *_a, **_kw: SimpleNamespace(
            returncode=0,
            stdout=json.dumps([{"id": "dotfiles-8jv.2", "priority": 2, "title": "Collect Beads IDs"}]),
        ),
    )

    lines = render_browse_lines(repo, scope="ready")
    assert len(lines) == 1
    assert lines[0].startswith("dotfiles-8jv.2\t")
    assert "P2 Collect Beads IDs" in lines[0]


def test_build_fzf_command_includes_listen_preview_and_binds(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setattr("termbud.cli.beads._resolve_bat_bin", lambda: "/usr/bin/bat")
    sock = tmp_path / "beads.sock"
    scope_file = tmp_path / "beads.scope"
    cmd = build_fzf_command(tmp_path, scope="session", scope_file=scope_file, listen=sock, copy_cmd="wl-copy")
    assert cmd[0] == "fzf"
    assert "--id-nth" in cmd
    assert "--listen" in cmd
    assert str(sock) in cmd
    header_idx = cmd.index("--header")
    assert (
        cmd[header_idx + 1]
        == "Enter open · ^d deps · ^v show · ^b md · ^/ layout · ^y copy\n^s scope · ^r reload · Esc hide/clear · ^q close"
    )
    preview_idx = cmd.index("--preview")
    assert cmd[preview_idx + 1] == f"bd -C {tmp_path} show --id={{1}}"
    preview_win_idx = cmd.index("--preview-window")
    assert cmd[preview_win_idx + 1] == "right:55%:wrap,<45(down:60%:wrap)"
    preview2_idx = cmd.index("--preview2")
    assert cmd[preview2_idx + 1] == f"bd -C {tmp_path} dep tree {{1}} --direction=both"
    preview2_win_idx = cmd.index("--preview2-window")
    assert cmd[preview2_win_idx + 1] == "40%:wrap:hidden"
    preview2_label_idx = cmd.index("--preview2-label")
    assert cmd[preview2_label_idx + 1] == " deps "
    layout_idx = cmd.index("--layout")
    assert cmd[layout_idx + 1] == "reverse"
    assert "--bind=ctrl-d:toggle-preview2" in cmd
    assert f"--bind=ctrl-v:change-preview(bd -C {tmp_path} show --id={{1}})" in cmd
    assert (
        f"--bind=ctrl-b:change-preview(bd -C {tmp_path} show --id={{1}} --no-color"
        " | /usr/bin/bat -l markdown --style=plain --color=always)"
    ) in cmd
    assert "--bind=ctrl-/:change-preview-window(right:55%:wrap|down:60%:wrap|hidden)" in cmd
    assert "--bind=alt-j:preview2-down,alt-k:preview2-up" in cmd
    assert any(arg.startswith("--bind=enter:execute(") for arg in cmd)
    assert any(arg.startswith("--bind=ctrl-y:execute-silent(") and "wl-copy" in arg for arg in cmd)
    assert any(arg.startswith("--bind=ctrl-s:reload(") and "--cycle-scope" in arg for arg in cmd)
    assert any(
        arg.startswith("--bind=ctrl-r:reload(") and arg.endswith("+refresh-preview+refresh-preview2") for arg in cmd
    )


def test_build_fzf_command_ctrl_b_falls_back_when_bat_missing(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setattr("termbud.cli.beads._resolve_bat_bin", lambda: None)
    repo = tmp_path / "my repo"
    repo.mkdir()
    scope_file = tmp_path / "beads.scope"
    cmd = build_fzf_command(repo, scope="session", scope_file=scope_file, copy_cmd="wl-copy")
    expected_show = f"bd -C '{repo}' show --id={{1}}"
    assert f"--bind=ctrl-b:change-preview({expected_show})" in cmd
    preview2_idx = cmd.index("--preview2")
    assert cmd[preview2_idx + 1] == f"bd -C '{repo}' dep tree {{1}} --direction=both"
    assert "--bind=ctrl-d:toggle-preview2" in cmd


def test_run_browse_auto_opened_does_not_lock_zellij_mode(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    repo = _make_beads_repo(tmp_path)
    monkeypatch.setenv("ZELLIJ", "0")
    zellij_calls: list[tuple[str, ...]] = []
    monkeypatch.setattr("termbud.cli.beads.zellij_action", lambda *a: zellij_calls.append(a))
    monkeypatch.setattr("termbud.cli.beads.render_browse_lines", lambda *_a, **_kw: [])
    monkeypatch.setattr(
        "termbud.cli.beads.subprocess.run",
        lambda *_a, **_kw: SimpleNamespace(returncode=0),
    )

    assert run_browse(cwd=repo, auto_opened=True, base_state_dir=tmp_path / "state") == 0
    assert zellij_calls == []

    assert run_browse(cwd=repo, auto_opened=False, base_state_dir=tmp_path / "state") == 0
    assert ("switch-mode", "locked") in zellij_calls


def test_owner_watchdog_aborts_when_owners_die(socket_dir: Path):
    sock = socket_dir / "watchdog.sock"
    # Write a guaranteed-dead PID directly to the owners file.
    owners_path(sock).write_text(json.dumps([999_999_999]), encoding="utf-8")

    received: list[str] = []
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(str(sock))
    server.listen(2)
    server.settimeout(2.0)

    def _serve() -> None:
        try:
            conn, _ = server.accept()
            with conn:
                data = conn.recv(4096).decode("utf-8", errors="replace")
                received.append(data.split("\r\n\r\n", 1)[1] if "\r\n\r\n" in data else "")
                conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n")
        except OSError:
            pass
        finally:
            server.close()

    srv_thread = threading.Thread(target=_serve, daemon=True)
    srv_thread.start()

    stop_event = threading.Event()
    wd = _start_owner_watchdog(sock, stop_event, poll_interval=0.05)
    wd.join(timeout=1.5)
    srv_thread.join(timeout=1.5)
    stop_event.set()
    time.sleep(0.01)

    assert received == ["abort"]


def test_cli_beads_browse_rejects_invalid_scope():
    result = runner.invoke(app, ["beads", "browse", "--scope", "bogus"])
    assert result.exit_code == 2
    assert "invalid scope" in result.stderr


def test_run_browse_listen_auto_derives_and_cleans_socket(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    repo = _make_beads_repo(tmp_path, project_id="proj-auto")
    runtime = tmp_path / "runtime"
    expected_sock = socket_path("work", "proj-auto", base_runtime_dir=runtime)
    runtime.mkdir(parents=True)
    expected_sock.write_text("stale", encoding="utf-8")

    monkeypatch.setenv("ZELLIJ", "0")
    monkeypatch.setenv("ZELLIJ_SESSION_NAME", "work")
    monkeypatch.setattr("termbud.cli.beads.render_browse_lines", lambda *_a, **_kw: [])
    monkeypatch.setattr("termbud.cli.beads.resolve_bd_cmd", lambda _r: ["bd"])

    captured_cmd: list[str] = []

    def fake_run(cmd, **_kwargs):
        captured_cmd.extend(cmd)
        # Stale socket must be unlinked before fzf launches.
        assert not expected_sock.exists()
        expected_sock.write_text("active", encoding="utf-8")
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr("termbud.cli.beads.subprocess.run", fake_run)

    rc = run_browse(
        cwd=repo,
        listen_auto=True,
        stay_open=True,
        base_state_dir=tmp_path / "state",
        base_runtime_dir=runtime,
    )
    assert rc == 0
    assert "--listen" in captured_cmd
    assert str(expected_sock) in captured_cmd
    assert any(arg.startswith("--bind=esc:transform(") and "beads _esc)" in arg for arg in captured_cmd)
    assert "--bind=ctrl-q:abort" in captured_cmd
    # Socket is cleaned up on exit.
    assert not expected_sock.exists()


def test_build_fzf_command_stay_open_esc_binds(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    scope_file = tmp_path / "beads.scope"
    monkeypatch.setattr("termbud.cli.beads._resolve_termbud_bin", lambda: "/usr/local/bin/termbud")

    monkeypatch.setenv("ZELLIJ", "0")
    in_zellij_cmd = build_fzf_command(tmp_path, scope="session", scope_file=scope_file, stay_open=True)
    assert "--bind=esc:transform(/usr/local/bin/termbud beads _esc)" in in_zellij_cmd
    assert "--bind=ctrl-q:abort" in in_zellij_cmd

    monkeypatch.delenv("ZELLIJ", raising=False)
    outside_zellij_cmd = build_fzf_command(tmp_path, scope="session", scope_file=scope_file, stay_open=True)
    assert "--bind=esc:clear-query" in outside_zellij_cmd
    assert "--bind=ctrl-q:abort" in outside_zellij_cmd

    normal_cmd = build_fzf_command(tmp_path, scope="session", scope_file=scope_file, stay_open=False)
    assert not any(arg.startswith("--bind=esc:") for arg in normal_cmd)
    assert "--bind=ctrl-q:abort" not in normal_cmd


class _FakeZellijClient:
    def __init__(self, panes: list[PaneSummary] | Exception) -> None:
        self._panes = panes

    def list_panes(self, *, all_fields: bool = True) -> list[PaneSummary]:
        if isinstance(self._panes, Exception):
            raise self._panes
        return list(self._panes)


def test_is_pane_floating_matches_terminal_pane_and_ignores_plugins(monkeypatch: pytest.MonkeyPatch):
    panes = [
        PaneSummary(pane_id="23", is_plugin=True, is_floating=True),
        PaneSummary(pane_id="23", is_plugin=False, is_floating=False),
        PaneSummary(pane_id="terminal_42", is_plugin=False, is_floating=True),
    ]
    client = _FakeZellijClient(panes)

    monkeypatch.setenv("ZELLIJ_PANE_ID", "23")
    assert is_pane_floating(client=client) is False
    assert is_pane_floating("terminal_23", client=client) is False
    assert is_pane_floating("42", client=client) is True
    assert is_pane_floating("terminal_42", client=client) is True
    assert is_pane_floating("999", client=client) is False

    monkeypatch.delenv("ZELLIJ_PANE_ID", raising=False)
    assert is_pane_floating(client=client) is False


def test_is_pane_floating_fails_safe_on_zellij_error():
    client = _FakeZellijClient(ZellijError("boom", command=("zellij",), returncode=1))
    assert is_pane_floating("23", client=client) is False


def test_handle_stay_open_esc_hides_only_when_floating(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("ZELLIJ", "0")
    monkeypatch.setenv("ZELLIJ_PANE_ID", "23")
    actions: list[tuple[str, ...]] = []
    monkeypatch.setattr("termbud.cli.beads.zellij_action", lambda *a: actions.append(a))

    floating_client = _FakeZellijClient([PaneSummary(pane_id="23", is_plugin=False, is_floating=True)])
    assert handle_stay_open_esc(client=floating_client) == ""
    assert actions == [("hide-floating-panes",)]

    # After embedding (e.g. project.kdl or Ctrl-p -> e), Esc clears query and does not toggle floating panes.
    actions.clear()
    embedded_client = _FakeZellijClient([PaneSummary(pane_id="23", is_plugin=False, is_floating=False)])
    assert handle_stay_open_esc(client=embedded_client) == "clear-query"
    assert actions == []

    # Outside Zellij, Esc always clears query.
    monkeypatch.delenv("ZELLIJ", raising=False)
    assert handle_stay_open_esc(client=floating_client) == "clear-query"
    assert actions == []


def test_cli_beads_esc_floating_vs_embedded(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("ZELLIJ", "0")
    monkeypatch.setenv("ZELLIJ_PANE_ID", "7")
    actions: list[tuple[str, ...]] = []
    monkeypatch.setattr("termbud.cli.beads.zellij_action", lambda *a: actions.append(a))

    monkeypatch.setattr(
        "termbud.cli.beads.ZellijClient.list_panes",
        lambda _self, **_kw: [PaneSummary(pane_id="7", is_plugin=False, is_floating=True)],
    )
    floating_res = runner.invoke(app, ["beads", "_esc"])
    assert floating_res.exit_code == 0
    assert floating_res.stdout == ""
    assert actions == [("hide-floating-panes",)]

    actions.clear()
    monkeypatch.setattr(
        "termbud.cli.beads.ZellijClient.list_panes",
        lambda _self, **_kw: [PaneSummary(pane_id="7", is_plugin=False, is_floating=False)],
    )
    embedded_res = runner.invoke(app, ["beads", "_esc"])
    assert embedded_res.exit_code == 0
    assert embedded_res.stdout.strip() == "clear-query"
    assert actions == []


class _FakeToggleZellijClient:
    def __init__(self, panes: list[PaneSummary]) -> None:
        self._panes = panes
        self.focused: list[str] = []
        self.spawned: list[dict[str, object]] = []

    def list_panes(self, *, all_fields: bool = True) -> list[PaneSummary]:
        return list(self._panes)

    def focus_pane_id(self, pane_id: str) -> None:
        self.focused.append(pane_id)

    def new_pane(
        self,
        command=(),
        *,
        floating: bool = False,
        no_focus: bool = False,
        close_on_exit: bool = False,
        cwd=None,
        name=None,
        direction=None,
        x=None,
        y=None,
        width=None,
        height=None,
        pinned=None,
        tab_id=None,
    ) -> str:
        self.spawned.append(
            {
                "command": list(command),
                "floating": floating,
                "no_focus": no_focus,
                "close_on_exit": close_on_exit,
                "cwd": cwd,
                "name": name,
                "x": x,
                "y": y,
                "width": width,
                "height": height,
            }
        )
        return "terminal_99"


def test_toggle_beads_drawer_toggles_existing_floating_pane(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("ZELLIJ", "0")
    monkeypatch.setenv("ZELLIJ_PANE_ID", "10")
    actions: list[tuple[str, ...]] = []
    monkeypatch.setattr("termbud.cli.beads.zellij_action", lambda *a: actions.append(a))

    client = _FakeToggleZellijClient(
        [
            PaneSummary(pane_id="10", tab_id="1", is_focused=True, is_floating=False, title="zsh"),
            PaneSummary(pane_id="11", tab_id="1", is_floating=True, title="Beads"),
        ]
    )
    assert toggle_beads_drawer(client=client) == "toggled-floating"
    assert actions == [("toggle-floating-panes",)]
    assert client.focused == []
    assert client.spawned == []


def test_toggle_beads_drawer_focuses_existing_embedded_pane_by_command(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("ZELLIJ", "0")
    monkeypatch.setenv("ZELLIJ_PANE_ID", "10")
    actions: list[tuple[str, ...]] = []
    monkeypatch.setattr("termbud.cli.beads.zellij_action", lambda *a: actions.append(a))

    client = _FakeToggleZellijClient(
        [
            PaneSummary(pane_id="10", tab_id="1", is_focused=True, is_floating=False, title="host"),
            PaneSummary(
                pane_id="12",
                tab_id="1",
                is_floating=False,
                title="custom",
                raw={"terminal_command": "termbud beads browse --listen-auto --stay-open"},
            ),
        ]
    )
    assert toggle_beads_drawer(client=client) == "focused-embedded"
    assert client.focused == ["12"]
    assert actions == []
    assert client.spawned == []


def test_toggle_beads_drawer_spawns_right_side_pane_when_missing_in_current_tab(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    repo = _make_beads_repo(tmp_path)
    subdir = repo / "sub"
    subdir.mkdir()

    monkeypatch.setenv("ZELLIJ", "0")
    monkeypatch.setenv("ZELLIJ_PANE_ID", "20")
    monkeypatch.setattr("termbud.cli.beads._resolve_termbud_bin", lambda: "/usr/local/bin/termbud")
    actions: list[tuple[str, ...]] = []
    monkeypatch.setattr("termbud.cli.beads.zellij_action", lambda *a: actions.append(a))

    # Beads pane exists only in tab 0; current tab is tab 2 with no Beads pane.
    client = _FakeToggleZellijClient(
        [
            PaneSummary(pane_id="1", tab_id="0", is_floating=True, title="Beads"),
            PaneSummary(
                pane_id="20",
                tab_id="2",
                is_focused=True,
                is_floating=False,
                title="zsh",
                raw={"command_state": {"cwd": {"path": str(subdir)}}},
            ),
        ]
    )
    assert toggle_beads_drawer(client=client) == "spawned"
    assert actions == []
    assert client.focused == []
    assert len(client.spawned) == 1
    call = client.spawned[0]
    assert call["command"] == [
        "/usr/local/bin/termbud",
        "beads",
        "browse",
        "--listen-auto",
        "--stay-open",
        "--watch-panes",
    ]
    assert call["floating"] is True
    assert call["no_focus"] is False
    assert call["close_on_exit"] is True
    assert call["name"] == "Beads"
    assert call["x"] == "65%"
    assert call["y"] == "2%"
    assert call["width"] == "34%"
    assert call["height"] == "94%"
    assert call["cwd"] == repo


def test_toggle_beads_drawer_exits_quietly_outside_beads_repo(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    plain = tmp_path / "plain"
    plain.mkdir()
    monkeypatch.setenv("ZELLIJ", "0")
    monkeypatch.setenv("ZELLIJ_PANE_ID", "30")
    actions: list[tuple[str, ...]] = []
    monkeypatch.setattr("termbud.cli.beads.zellij_action", lambda *a: actions.append(a))

    client = _FakeToggleZellijClient(
        [PaneSummary(pane_id="30", tab_id="3", is_focused=True, is_floating=False, cwd=str(plain))]
    )
    assert toggle_beads_drawer(client=client) == "no-beads-repo"
    assert actions == []
    assert client.spawned == []


def test_cli_beads_toggle_outside_zellij_exits_zero(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("ZELLIJ", raising=False)
    res = runner.invoke(app, ["beads", "toggle"])
    assert res.exit_code == 0
    assert res.stderr == ""


def test_run_browse_stay_open_exits_zero_outside_beads_repo(tmp_path: Path):
    non_beads = tmp_path / "plain"
    non_beads.mkdir()
    result = runner.invoke(app, ["beads", "browse", "--listen-auto", "--stay-open", "--cwd", str(non_beads)])
    assert result.exit_code == 0
    assert result.stderr == ""


def test_run_browse_stay_open_skips_zellij_locked_mode(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    repo = _make_beads_repo(tmp_path)
    monkeypatch.setenv("ZELLIJ", "0")
    zellij_calls: list[tuple[str, ...]] = []
    monkeypatch.setattr("termbud.cli.beads.zellij_action", lambda *a: zellij_calls.append(a))
    monkeypatch.setattr("termbud.cli.beads.render_browse_lines", lambda *_a, **_kw: [])
    monkeypatch.setattr("termbud.cli.beads.subprocess.run", lambda *_a, **_kw: SimpleNamespace(returncode=0))

    assert run_browse(cwd=repo, stay_open=True, base_state_dir=tmp_path / "state") == 0
    assert zellij_calls == []


def test_run_browse_watch_panes_reloads_live_and_stops_cleanly(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    socket_dir: Path,
):
    repo = _make_beads_repo(tmp_path, project_id="proj-watch")
    state = tmp_path / "state"
    sock = socket_dir / "browse.sock"

    monkeypatch.setenv("ZELLIJ", "0")
    monkeypatch.setenv("ZELLIJ_SESSION_NAME", "dev")
    monkeypatch.setenv("ZELLIJ_PANE_ID", "4")
    monkeypatch.setattr("termbud.cli.beads.render_browse_lines", lambda *_a, **_kw: [])
    monkeypatch.setattr("termbud.cli.beads.resolve_bd_cmd", lambda _r: ["bd"])

    watcher_started = threading.Event()
    watcher_stopped = threading.Event()
    reload_received: list[str] = []
    captured_anchor: Path | None = None
    captured_excluded: frozenset[str] = frozenset()

    def fake_watch(self, **_kwargs):
        nonlocal captured_anchor, captured_excluded
        captured_anchor = self._anchor_root
        captured_excluded = self._exclude_pane_ids
        watcher_started.set()
        # Wait until fake fzf binds the Unix socket, then emit a mention from another pane and excluded self pane.
        for _ in range(100):
            if sock.exists():
                break
            time.sleep(0.01)
        assert self.process_pane_text("terminal_4", str(repo), "dotfiles-self") == []
        self.process_pane_text("terminal_9", str(repo), "Working on dotfiles-9ab")
        self._stop_event.wait(timeout=2.0)
        watcher_stopped.set()

    monkeypatch.setattr("termbud.cli.beads.PaneBeadsWatcher.watch", fake_watch)

    def fake_fzf_run(cmd, **_kwargs):
        assert "--listen" in cmd
        assert str(sock) in cmd
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        server.bind(str(sock))
        server.listen(2)
        server.settimeout(2.0)
        try:
            conn, _ = server.accept()
            with conn:
                data = conn.recv(4096).decode("utf-8", errors="replace")
                body = data.split("\r\n\r\n", 1)[1] if "\r\n\r\n" in data else ""
                reload_received.append(body)
                conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n")
        finally:
            server.close()
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr("termbud.cli.beads.subprocess.run", fake_fzf_run)

    rc = run_browse(
        cwd=repo,
        listen=sock,
        stay_open=True,
        watch_panes=True,
        base_state_dir=state,
        base_runtime_dir=socket_dir,
    )
    assert rc == 0
    assert watcher_started.is_set()
    assert watcher_stopped.is_set()
    assert captured_anchor == repo.resolve()
    assert "4" in captured_excluded
    assert "terminal_4" in captured_excluded
    assert len(reload_received) == 1
    assert reload_received[0].startswith("reload(")
    assert not sock.exists()


def test_cli_beads_browse_help_includes_watch_panes():
    result = runner.invoke(app, ["beads", "browse", "--help"], env={"NO_COLOR": "1", "TERM": "dumb"})
    assert result.exit_code == 0
    plain = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", result.stdout)
    assert "--watch-panes" in plain
