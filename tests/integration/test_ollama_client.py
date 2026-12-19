import shutil
import subprocess
from pathlib import Path

import pytest

from chezmoi_cli import ChezmoiCli

SOURCE = Path(__file__).resolve().parents[2] / "src/chezmoi"
WRAPPER = Path("dot_local/bin/dotfiles/executable_ollama.tmpl")


@pytest.fixture
def apply_wrapper(tmp_path):
    source = tmp_path / "source"
    source_wrapper = source / WRAPPER
    source_wrapper.parent.mkdir(parents=True)
    shutil.copyfile(SOURCE / WRAPPER, source_wrapper)

    destination = tmp_path / "destination"
    destination.mkdir()
    cli = ChezmoiCli(
        source=source,
        destination=destination,
        config="/dev/null",
        config_format="toml",
        no_tty=True,
        persistent_state=tmp_path / "state.boltdb",
    )
    target = destination / ".local/bin/dotfiles/ollama"

    def apply(release):
        data = {
            "chezmoi": {"os": "linux", "kernel": {"osrelease": release}},
            "wsl": {"windows_integration": True},
            "local": {"mise": {"global_tools": {"ollama": {"installation_method": "windows_client"}}}},
        }
        cli.apply(force=True, override_data=data).run(check=True)
        return target

    return apply


@pytest.fixture
def wrapper(apply_wrapper):
    return apply_wrapper("microsoft-wsl2")


def test_apply_removes_wrapper_outside_wsl(wrapper, apply_wrapper):
    assert wrapper.is_file()
    apply_wrapper("generic")
    assert not wrapper.exists()


def test_wrapper_forwards_arguments_and_exit_status(tmp_path, wrapper):
    exe = tmp_path / "ollama.exe"
    exe.write_text('#!/bin/sh\nprintf "<%s>\\n" "$@"\nexit 23\n')
    exe.chmod(0o755)
    result = subprocess.run(
        ["/bin/sh", str(wrapper), "run", "two words", ""],
        env={"PATH": str(tmp_path)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.stdout == "<run>\n<two words>\n<>\n"
    assert result.returncode == 23


def test_wrapper_reports_missing_windows_client(tmp_path, wrapper):
    result = subprocess.run(
        ["/bin/sh", str(wrapper)], env={"PATH": str(tmp_path)}, capture_output=True, text=True, check=False
    )
    assert result.returncode == 127
    assert "ollama.exe is not available" in result.stderr
