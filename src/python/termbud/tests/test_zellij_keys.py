from __future__ import annotations

import io
import re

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
    for key in ("Ctrl+y", "Alt+b", "Alt+B", "Alt+/", "Alt+?", "Super+t"):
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
