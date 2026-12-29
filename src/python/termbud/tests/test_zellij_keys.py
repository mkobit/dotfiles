from __future__ import annotations

import io
import re
import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from termbud.cli.zellij import _wait_for_dismiss
from termbud.main import app

runner = CliRunner()

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def _strip_ansi(text: str) -> str:
    return _ANSI_RE.sub("", text)


def test_zellij_keys_lists_ctrl_modes_and_custom_keybinds(monkeypatch: pytest.MonkeyPatch) -> None:
    waited: list[bool] = []
    monkeypatch.setattr("termbud.cli.zellij._wait_for_dismiss", lambda: waited.append(True))

    result = runner.invoke(app, ["zellij", "keys"], env={"NO_COLOR": "1", "TERM": "dumb"})
    assert result.exit_code == 0, result.stderr
    assert waited == []

    plain = _strip_ansi(result.stdout)
    for key in ("Ctrl+p", "Ctrl+t", "Ctrl+n", "Ctrl+h", "Ctrl+s", "Ctrl+o", "Ctrl+g", "Ctrl+q"):
        assert key in plain
    for key in ("Alt+h/j/k/l", "Alt+n", "Alt+f", "Alt+i / o", "Alt++ / -", "Alt+[ / ]"):
        assert key in plain
    for key in ("Ctrl+y", "Alt+p", "Alt+b", "Alt+B", "Alt+/", "Alt+?", "Super+t"):
        assert key in plain
    assert "Press any key" not in plain


def test_zellij_keys_wait_flag_waits_for_dismiss(monkeypatch: pytest.MonkeyPatch) -> None:
    waited: list[bool] = []
    monkeypatch.setattr("termbud.cli.zellij._wait_for_dismiss", lambda: waited.append(True))

    result = runner.invoke(app, ["zellij", "keys", "--wait"], env={"NO_COLOR": "1", "TERM": "dumb"})
    assert result.exit_code == 0, result.stderr
    assert waited == [True]
    assert "Press any key" in _strip_ansi(result.stdout)


def test_zellij_keys_no_wait_skips_dismiss_even_when_tty(monkeypatch: pytest.MonkeyPatch) -> None:
    waited: list[bool] = []
    monkeypatch.setattr("termbud.cli.zellij._wait_for_dismiss", lambda: waited.append(True))

    result = runner.invoke(app, ["zellij", "keys", "--no-wait"], env={"NO_COLOR": "1", "TERM": "dumb"})
    assert result.exit_code == 0, result.stderr
    assert waited == []


def test_wait_for_dismiss_handles_non_tty_and_eof(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO("q"))
    _wait_for_dismiss()

    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    _wait_for_dismiss()


def test_zellij_keys_notify_requires_zellij_pane(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("ZELLIJ_PANE_ID", raising=False)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))

    result = runner.invoke(app, ["zellij", "keys", "--notify"])
    assert result.exit_code == 1
    assert "ZELLIJ_PANE_ID" in result.stderr


def test_zellij_keys_notify_toggles_popup_and_respects_expiry(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    calls: list[list[str]] = []
    now = [1000.0]

    def fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        calls.append(list(cmd))
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setenv("ZELLIJ_PANE_ID", "0")
    monkeypatch.setenv("ZELLIJ_SESSION_NAME", "test-session")
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setattr("termbud.cli.zellij.subprocess.run", fake_run)
    monkeypatch.setattr("termbud.cli.zellij.time.time", lambda: now[0])

    # First press opens native no-input notify popup with all keybind groups.
    first = runner.invoke(app, ["zellij", "keys", "--notify", "--at", "bottom-right", "--timeout", "15"])
    assert first.exit_code == 0, first.stderr
    assert len(calls) == 1
    notify_cmd = calls[0]
    assert notify_cmd[:4] == ["zellij", "prompt", "notify", "--title"]
    assert "--at" in notify_cmd and "bottom-right" in notify_cmd
    assert "--no-pane-name" in notify_cmd
    assert "--no-tab-name" in notify_cmd
    assert "--timeout" in notify_cmd and "15s" in notify_cmd
    body = notify_cmd[-1]
    for needle in ("Ctrl+p", "Ctrl+o", "Alt+h/j/k/l", "Alt+p", "Alt+b", "Alt+B", "Alt+/", "Alt+?", "Ctrl+y"):
        assert needle in body

    # Second press within timeout dismisses info popups instead of opening another.
    now[0] = 1005.0
    second = runner.invoke(app, ["zellij", "keys", "--notify", "--timeout", "15"])
    assert second.exit_code == 0, second.stderr
    assert calls[1] == ["zellij", "action", "dismiss-info-popups"]

    # Third press opens notify again because dismiss cleared the active state.
    now[0] = 1006.0
    third = runner.invoke(app, ["zellij", "keys", "--notify", "--timeout", "15"])
    assert third.exit_code == 0, third.stderr
    assert calls[2][:3] == ["zellij", "prompt", "notify"]

    # After timeout expires, next press opens notify directly without calling dismiss.
    now[0] = 1030.0
    fourth = runner.invoke(app, ["zellij", "keys", "--timeout", "15", "--notify"])
    assert fourth.exit_code == 0, fourth.stderr
    assert calls[3][:3] == ["zellij", "prompt", "notify"]


def test_zellij_keys_notify_propagates_zellij_error(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    def fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(cmd, 2, stdout="", stderr="No user is attached")

    monkeypatch.setenv("ZELLIJ_PANE_ID", "0")
    monkeypatch.setenv("ZELLIJ_SESSION_NAME", "err-session")
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setattr("termbud.cli.zellij.subprocess.run", fake_run)

    result = runner.invoke(app, ["zellij", "keys", "--notify"])
    assert result.exit_code == 2
    assert "No user is attached" in result.stderr
