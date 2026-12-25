from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

import pytest

from termbud.hooks.beads import (
    _reload_action_for,
    active_owners,
    handle_hook,
    load_mentions,
    lock_path,
    main,
    owners_path,
    register_owner,
    runtime_dir,
    send_fzf_action,
    socket_path,
)


def _make_beads_repo(tmp_path: Path, *, prefix: str = "dotfiles", project_id: str = "proj-123") -> Path:
    repo = tmp_path / "repo"
    (repo / ".beads").mkdir(parents=True)
    (repo / ".beads" / "config.yaml").write_text(f'issue-prefix: "{prefix}"\n', encoding="utf-8")
    (repo / ".beads" / "metadata.json").write_text(
        json.dumps({"project_id": project_id, "dolt_database": prefix}),
        encoding="utf-8",
    )
    return repo


def _start_unix_http_server(sock_path: Path) -> tuple[list[str], threading.Event, threading.Thread]:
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
    return received, ready, thread


def test_beads_hook_module_has_no_typer_or_rich_imports():
    repo_src = Path(__file__).resolve().parents[1]
    env = {**os.environ, "PYTHONPATH": str(repo_src)}
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys, termbud.hooks.beads; assert 'typer' not in sys.modules and 'rich' not in sys.modules",
        ],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr


def test_handle_hook_ignores_non_beads_repo(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    plain = tmp_path / "plain"
    plain.mkdir()
    monkeypatch.setattr(
        "termbud.lib.beads.subprocess.run",
        lambda *_a, **_kw: subprocess.CompletedProcess([], 128, "", ""),
    )
    ids = handle_hook(
        {"cwd": str(plain), "prompt": "dotfiles-8jv.2"},
        agent="claude",
        base_state_dir=tmp_path / "state",
        base_runtime_dir=tmp_path / "run",
    )
    assert ids == []
    assert not (tmp_path / "state").exists()


def test_handle_hook_extracts_and_persists_mentions_across_agents(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.delenv("ZELLIJ", raising=False)
    monkeypatch.delenv("BEADS_ISSUE_PREFIX", raising=False)
    repo = _make_beads_repo(tmp_path)
    state = tmp_path / "state"
    run = tmp_path / "run"

    ids1 = handle_hook(
        {"cwd": str(repo), "prompt": "Inspect dotfiles-8jv.1", "tool_output": "See dotfiles-8jv.2"},
        agent="claude",
        base_state_dir=state,
        base_runtime_dir=run,
    )
    assert ids1 == ["dotfiles-8jv.1", "dotfiles-8jv.2"]

    ids2 = handle_hook(
        {
            "workspacePaths": [str(repo)],
            "lastUserInput": "Check dotfiles-8jv.3",
            "toolCall": {"name": "run_command", "args": {"CommandLine": "bd show dotfiles-8jv.2"}},
        },
        agent="agy",
        base_state_dir=state,
        base_runtime_dir=run,
    )
    assert ids2 == ["dotfiles-8jv.3", "dotfiles-8jv.2"]

    mentions = load_mentions("proj-123", base_state_dir=state)
    assert len(mentions) == 3
    assert {m["id"] for m in mentions[:2]} == {"dotfiles-8jv.2", "dotfiles-8jv.3"}
    assert mentions[2]["id"] == "dotfiles-8jv.1"
    by_id = {m["id"]: m for m in mentions}
    assert by_id["dotfiles-8jv.2"]["agent"] == "agy"


def test_handle_hook_tails_transcript_by_byte_offset_on_stop(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.delenv("ZELLIJ", raising=False)
    monkeypatch.delenv("BEADS_ISSUE_PREFIX", raising=False)
    repo = _make_beads_repo(tmp_path)
    transcript = tmp_path / "transcript.jsonl"
    transcript.write_text('{"text":"First mention dotfiles-a1b"}\n', encoding="utf-8")
    state = tmp_path / "state"

    ids1 = handle_hook(
        {"cwd": str(repo), "hookEventName": "Stop", "transcriptPath": str(transcript)},
        agent="agy",
        base_state_dir=state,
        base_runtime_dir=tmp_path / "run",
    )
    assert ids1 == ["dotfiles-a1b"]

    # Second Stop with no new bytes yields nothing.
    ids2 = handle_hook(
        {"cwd": str(repo), "hookEventName": "Stop", "transcriptPath": str(transcript)},
        agent="agy",
        base_state_dir=state,
        base_runtime_dir=tmp_path / "run",
    )
    assert ids2 == []

    # Appending a new line scans only the delta.
    with transcript.open("a", encoding="utf-8") as handle:
        handle.write('{"text":"Second mention dotfiles-c2d.4"}\n')
    ids3 = handle_hook(
        {"cwd": str(repo), "hookEventName": "Stop", "transcriptPath": str(transcript)},
        agent="agy",
        base_state_dir=state,
        base_runtime_dir=tmp_path / "run",
    )
    assert ids3 == ["dotfiles-c2d.4"]


def test_handle_hook_does_not_spawn_pane_by_default(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setenv("ZELLIJ", "0")
    monkeypatch.setenv("ZELLIJ_SESSION_NAME", "dev")
    monkeypatch.delenv("BEADS_ISSUE_PREFIX", raising=False)
    repo = _make_beads_repo(tmp_path)
    state = tmp_path / "state"
    run = tmp_path / "run"

    spawned: list[list[str]] = []
    monkeypatch.setattr("termbud.hooks.beads.subprocess.Popen", lambda cmd, **_kw: spawned.append(list(cmd)))

    ids = handle_hook(
        {"cwd": str(repo), "prompt": "Look at dotfiles-8jv.2"},
        agent="codex",
        owner_pid=os.getpid(),
        base_state_dir=state,
        base_runtime_dir=run,
    )
    assert ids == ["dotfiles-8jv.2"]
    assert spawned == []


def test_handle_hook_auto_opens_unfocused_pane_when_opted_in(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setenv("ZELLIJ", "0")
    monkeypatch.setenv("ZELLIJ_SESSION_NAME", "dev")
    monkeypatch.delenv("BEADS_ISSUE_PREFIX", raising=False)
    repo = _make_beads_repo(tmp_path)
    state = tmp_path / "state"
    run = tmp_path / "run"

    spawned: list[list[str]] = []

    def fake_popen(cmd, **_kwargs):
        spawned.append(list(cmd))

    monkeypatch.setattr("termbud.hooks.beads.subprocess.Popen", fake_popen)

    ids = handle_hook(
        {"cwd": str(repo), "prompt": "Look at dotfiles-8jv.2"},
        agent="codex",
        auto_open=True,
        owner_pid=os.getpid(),
        base_state_dir=state,
        base_runtime_dir=run,
    )
    assert ids == ["dotfiles-8jv.2"]
    assert len(spawned) == 1
    cmd = spawned[0]
    assert cmd[:6] == ["zellij", "action", "new-pane", "--floating", "--no-focus", "--close-on-exit"]
    assert "--auto-opened" in cmd
    assert "--listen" in cmd
    sock = socket_path("dev", "proj-123", base_runtime_dir=run)
    assert active_owners(sock) == [os.getpid()]


def test_handle_hook_reloads_existing_socket_without_spawning(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, socket_dir: Path
):
    monkeypatch.setenv("ZELLIJ", "0")
    monkeypatch.setenv("ZELLIJ_SESSION_NAME", "dev")
    monkeypatch.delenv("BEADS_ISSUE_PREFIX", raising=False)
    repo = _make_beads_repo(tmp_path)
    state = tmp_path / "state"
    run = socket_dir
    sock = socket_path("dev", "proj-123", base_runtime_dir=run)
    received, _, thread = _start_unix_http_server(sock)

    spawned: list[Any] = []
    monkeypatch.setattr("termbud.hooks.beads.subprocess.Popen", lambda *a, **kw: spawned.append(a))

    ids = handle_hook(
        {"cwd": str(repo), "prompt": "Reload dotfiles-8jv.2"},
        agent="claude",
        owner_pid=os.getpid(),
        base_state_dir=state,
        base_runtime_dir=run,
    )
    thread.join(timeout=2.0)

    assert ids == ["dotfiles-8jv.2"]
    assert spawned == []
    assert len(received) == 1
    assert received[0].startswith("reload(")
    assert "beads _list" in received[0]


def test_handle_hook_close_sends_abort_only_when_last_owner_exits(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, socket_dir: Path
):
    monkeypatch.setenv("ZELLIJ", "0")
    monkeypatch.setenv("ZELLIJ_SESSION_NAME", "dev")
    repo = _make_beads_repo(tmp_path)
    run = socket_dir
    sock = socket_path("dev", "proj-123", base_runtime_dir=run)
    register_owner(sock, os.getpid())
    register_owner(sock, os.getppid())

    # Removing one live owner while another remains does NOT send abort.
    aborts: list[str] = []
    monkeypatch.setattr("termbud.hooks.beads.send_fzf_action", lambda _s, action, **_kw: aborts.append(action) or True)
    handle_hook(
        {"cwd": str(repo)},
        agent="claude",
        close=True,
        owner_pid=os.getppid(),
        base_state_dir=tmp_path / "state",
        base_runtime_dir=run,
    )
    assert aborts == []

    # Removing the final live owner sends abort over the real Unix socket.
    monkeypatch.undo()
    monkeypatch.setenv("ZELLIJ", "0")
    monkeypatch.setenv("ZELLIJ_SESSION_NAME", "dev")
    received, _, thread = _start_unix_http_server(sock)
    handle_hook(
        {"cwd": str(repo)},
        agent="claude",
        close=True,
        owner_pid=os.getpid(),
        base_state_dir=tmp_path / "state",
        base_runtime_dir=run,
    )
    thread.join(timeout=2.0)
    assert received == ["abort"]


def test_main_emits_empty_json_for_agy_even_on_invalid_stdin(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    monkeypatch.setattr(
        "sys.stdin", type("FakeStdin", (), {"isatty": lambda self: False, "read": lambda self: "{bad"})()
    )
    assert main(["--agent", "agy"]) == 0
    assert capsys.readouterr().out.strip() == "{}"


def test_send_fzf_action_returns_false_when_missing(tmp_path: Path):
    assert send_fzf_action(tmp_path / "missing.sock", "abort") is False


def test_reload_action_quotes_paths_with_spaces(tmp_path: Path):
    repo = tmp_path / "my repo"
    scope = tmp_path / "my scope.scope"
    action = _reload_action_for(repo, scope)
    assert f"'{repo}'" in action
    assert f"'{scope}'" in action


def test_socket_path_stays_under_macos_sun_path_limit_with_long_tmpdir(monkeypatch: pytest.MonkeyPatch):
    long_macos_tmpdir = "/var/folders/ab/1234567890abcdef1234567890abcdef/T"
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    monkeypatch.setattr("termbud.hooks.beads.tempfile.gettempdir", lambda: long_macos_tmpdir)

    sock = socket_path(
        "very-long-zellij-session-name-for-worktree-testing",
        "123e4567-e89b-12d3-a456-426614174000-extra-long-project-id",
    )
    assert sock.parent == runtime_dir()
    # macOS struct sockaddr_un.sun_path is 104 bytes including the NUL terminator.
    assert len(str(sock).encode("utf-8")) < 104
    assert sock.suffix == ".sock"
    assert sock.name.startswith("beads-")


def test_socket_path_is_deterministic_and_collision_resistant(tmp_path: Path):
    sock1 = socket_path("dev", "proj-123", base_runtime_dir=tmp_path)
    sock2 = socket_path("dev", "proj-123", base_runtime_dir=tmp_path)
    assert sock1 == sock2

    # Boundary-separated hashing avoids collisions like ("a-b", "c") vs ("a", "b-c").
    assert socket_path("a-b", "c", base_runtime_dir=tmp_path) != socket_path("a", "b-c", base_runtime_dir=tmp_path)

    # Sidecar paths stay consistent with the shortened socket stem.
    assert owners_path(sock1) == sock1.with_suffix(".owners.json")
    assert lock_path(sock1) == sock1.with_suffix(".lock")
    assert sock1.with_suffix(".scope").stem == sock1.stem
