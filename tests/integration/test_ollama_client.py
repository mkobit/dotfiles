import json
import os
import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest

from chezmoi_cli import ChezmoiCli

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "src/chezmoi"
WRAPPER = SOURCE / "dot_local/bin/dotfiles/executable_ollama.tmpl"


@pytest.fixture
def wrapper(tmp_path):
    data = {
        "chezmoi": {"os": "linux", "kernel": {"osrelease": "microsoft-wsl2"}},
        "wsl": {"windows_integration": True},
        "local": {"mise": {"global_tools": {"ollama": {"installation_method": "windows_client"}}}},
    }
    rendered = (
        ChezmoiCli(config="/dev/null", config_format="toml", source=ROOT, destination=tmp_path)
        .execute_template(file=WRAPPER, override_data=data)
        .run(check=True)
        .stdout
    )
    path = tmp_path / "wrapper"
    path.write_text(rendered)
    return path


@pytest.mark.parametrize(
    ("system", "release", "ci", "expected"),
    [
        ("linux", "6.1-microsoft-standard-WSL2", False, "windows_client"),
        ("linux", "6.1-generic", False, "mise"),
        ("linux", "6.1-microsoft-standard-WSL2", True, "none"),
        ("linux", "6.1-generic", True, "none"),
        ("darwin", "23.0", False, "none"),
    ],
)
def test_init_selects_ollama_installation(tmp_path, system, release, ci, expected):
    stub = tmp_path / "wslpath"
    stub.write_text("#!/bin/sh\nexit 0\n")
    stub.chmod(0o755)
    env = {**os.environ, "PATH": f"{tmp_path}:{os.defpath}"}
    env.pop("CI", None)
    if ci:
        env["CI"] = "true"
    result = (
        ChezmoiCli(
            executable=shutil.which("chezmoi"),
            config="/dev/null",
            config_format="toml",
            source=ROOT,
            destination=tmp_path,
        )
        .execute_template(
            file=SOURCE / ".chezmoi.toml.tmpl",
            init=True,
            override_data={"chezmoi": {"os": system, "kernel": {"osrelease": release}}},
        )
        .run(env=env, check=True)
    )
    data = tomllib.loads(result.stdout)["data"]
    assert data["local"]["mise"]["global_tools"]["ollama"]["installation_method"] == expected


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


@pytest.mark.parametrize(
    ("system", "release", "integration", "method", "present"),
    [
        ("linux", "microsoft-wsl2", True, "windows_client", True),
        ("linux", "generic", True, "windows_client", False),
        ("darwin", "microsoft", True, "windows_client", False),
        ("linux", "microsoft-wsl2", False, "windows_client", False),
        ("linux", "microsoft-wsl2", True, "mise", False),
    ],
)
def test_wrapper_created_or_removed_by_chezmoi(tmp_path, system, release, integration, method, present):
    data = {
        "chezmoi": {"os": system, "kernel": {"osrelease": release}},
        "wsl": {"windows_integration": integration},
        "local": {"mise": {"global_tools": {"ollama": {"installation_method": method}}}},
    }
    source = tmp_path / "source"
    destination = tmp_path / "destination"
    source_wrapper = source / WRAPPER.relative_to(SOURCE)
    source_wrapper.parent.mkdir(parents=True)
    shutil.copyfile(WRAPPER, source_wrapper)
    target = destination / ".local/bin/dotfiles/ollama"
    destination.mkdir()
    if not present:
        target.parent.mkdir(parents=True)
        target.write_text("previously managed wrapper\n")
    subprocess.run(
        [
            "chezmoi",
            "--source",
            str(source),
            "--destination",
            str(destination),
            "--config",
            "/dev/null",
            "--config-format",
            "toml",
            "--no-tty",
            "--persistent-state",
            str(tmp_path / "state.boltdb"),
            "--override-data",
            json.dumps(data),
            "apply",
            "--force",
        ],
        check=True,
    )
    assert target.exists() is present
    if present:
        assert os.access(target, os.X_OK)
        assert "exec ollama.exe" in target.read_text()
