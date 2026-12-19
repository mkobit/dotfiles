import os
import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest

from chezmoi_cli import ChezmoiCli

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "src/chezmoi"
WRAPPER = SOURCE / "dot_local/bin/executable_ollama"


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


def test_wrapper_forwards_arguments_and_exit_status(tmp_path):
    exe = tmp_path / "ollama.exe"
    exe.write_text('#!/bin/sh\nprintf "<%s>\\n" "$@"\nexit 23\n')
    exe.chmod(0o755)
    result = subprocess.run(
        ["/bin/sh", str(WRAPPER), "run", "two words", ""],
        env={"PATH": str(tmp_path)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.stdout == "<run>\n<two words>\n<>\n"
    assert result.returncode == 23


def test_wrapper_reports_missing_windows_client(tmp_path):
    result = subprocess.run(
        ["/bin/sh", str(WRAPPER)], env={"PATH": str(tmp_path)}, capture_output=True, text=True, check=False
    )
    assert result.returncode == 127
    assert "ollama.exe is not available" in result.stderr


@pytest.mark.parametrize(
    ("system", "release", "integration", "method", "ignored"),
    [
        ("linux", "microsoft-wsl2", True, "windows_client", False),
        ("linux", "generic", True, "windows_client", True),
        ("darwin", "microsoft", True, "windows_client", True),
        ("linux", "microsoft-wsl2", False, "windows_client", True),
        ("linux", "microsoft-wsl2", True, "mise", True),
    ],
)
def test_wrapper_only_managed_for_enabled_wsl(tmp_path, system, release, integration, method, ignored):
    data = {
        "chezmoi": {"os": system, "kernel": {"osrelease": release}},
        "wsl": {"windows_integration": integration},
        "local": {"mise": {"global_tools": {"ollama": {"installation_method": method}}}},
    }
    output = (
        ChezmoiCli(config="/dev/null", config_format="toml", source=ROOT, destination=tmp_path)
        .execute_template(file=SOURCE / "dot_local/bin/.chezmoiignore.tmpl", override_data=data)
        .run(check=True)
        .stdout
    )
    assert ("ollama" in output.splitlines()) is ignored
