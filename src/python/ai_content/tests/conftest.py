import os
import pwd
import shutil
from pathlib import Path

import pytest
from machine import Machine
from workspace import Workspace


@pytest.fixture(autouse=True)
def _temporary_home(tmp_path_factory, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path_factory.mktemp("home")))


@pytest.fixture
def workspace(tmp_path, capsys):
    return Workspace(tmp_path, capsys)


@pytest.fixture
def machine(tmp_path, monkeypatch, capsys):
    machine = Machine(tmp_path, capsys)
    monkeypatch.setenv("HOME", str(machine.home))
    monkeypatch.setenv("PATH", f"{machine.bin}{os.pathsep}/usr/bin{os.pathsep}/bin")
    for name in ("CLAUDE_CONFIG_DIR", "CODEX_HOME"):
        monkeypatch.delenv(name, raising=False)
    assert Path.home().resolve() != Path(pwd.getpwuid(os.getuid()).pw_dir).resolve()
    for name in ("claude", "codex", "agy"):
        assert shutil.which(name) == str(machine.bin / name)
    return machine
