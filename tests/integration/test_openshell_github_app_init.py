"""Chezmoi integration for the OpenShell GitHub App setup."""

import json
import os
import pty
import shutil
import subprocess
import tomllib
from dataclasses import replace
from pathlib import Path
from stat import S_IMODE

import pytest

from chezmoi_cli import ChezmoiCli

CHEZMOI_SOURCE = Path(__file__).resolve().parents[2] / "src" / "chezmoi"
APP_CONFIG = ".config/github-apps/mkobit-agent-dev.json"
ENROLL_COMMAND = ".local/bin/openshell-enroll-github-app"
GATEWAY_CONFIG = ".config/openshell/microvm-gateway.toml"
WSL_PLATFORM = {
    "chezmoi": {
        "os": "linux",
        "arch": "amd64",
        "kernel": {"osrelease": "5.15.0-microsoft-standard-WSL2"},
    },
}
KEY_CONTENTS = "Private key test contents"


@pytest.fixture
def cli(tmp_path: Path) -> ChezmoiCli:
    executable = shutil.which("chezmoi")
    assert executable is not None
    source = tmp_path / "source"
    shutil.copytree(CHEZMOI_SOURCE, source, ignore=shutil.ignore_patterns(".chezmoiexternals"))
    destination = tmp_path / "dest"
    destination.mkdir()
    return ChezmoiCli(
        executable=executable,
        config=tmp_path / "config.toml",
        config_format="toml",
        cache=tmp_path / "cache",
        destination=destination,
        source=source,
        persistent_state=tmp_path / "state.db",
        no_tty=True,
    )


@pytest.fixture
def metadata(tmp_path: Path) -> dict[str, str]:
    key = tmp_path / "private key.pem"
    key.write_text(KEY_CONTENTS, encoding="utf-8")
    return {"client_id": "Iv1.example", "installation_id": "123456", "key_file": str(key)}


@pytest.fixture
def wsl_env(tmp_path: Path) -> dict[str, str]:
    wslpath = tmp_path / "wslpath"
    wslpath.write_text("#!/bin/sh\nprintf '%s\\n' '/mnt/c/Users/example'\n", encoding="utf-8")
    wslpath.chmod(0o755)
    return {**os.environ, "PATH": f"{tmp_path}:{os.defpath}"}


@pytest.mark.parametrize(
    ("microvm", "opted_in", "managed_app"),
    [
        pytest.param(True, True, True, id="enabled"),
        pytest.param(True, False, False, id="declined"),
        pytest.param(True, None, False, id="missing"),
        pytest.param(False, True, False, id="microvm-disabled"),
    ],
)
def test_github_app_managed_targets(
    cli: ChezmoiCli,
    tmp_path: Path,
    metadata: dict[str, str],
    *,
    microvm: bool,
    opted_in: bool | None,
    managed_app: bool,
) -> None:
    override = {
        **WSL_PLATFORM,
        "local": {"bin": {"openshell": {"installation_method": "github_releases", "microvm": microvm}}},
    }
    if opted_in is not None:
        override["openshell"] = {"github_app": {"enabled": opted_in, **metadata}}

    destination = tmp_path / "dest"
    managed = set(cli.managed(override_data=override).run(check=True, timeout=15).stdout.splitlines())
    app_targets = {APP_CONFIG, ENROLL_COMMAND}
    assert managed & app_targets == (app_targets if managed_app else set())
    assert (GATEWAY_CONFIG in managed) is microvm

    if microvm:
        rendered = cli.cat(destination / GATEWAY_CONFIG, override_data=override).run(check=True, timeout=15).stdout
        gateway = tomllib.loads(rendered)["openshell"]["gateway"]
        assert gateway.get("enable_workspace_secrets") is (True if managed_app else None)
        assert KEY_CONTENTS not in rendered

    if managed_app:
        app_config = destination / APP_CONFIG
        app_config.parent.mkdir(parents=True)
        cli.apply(app_config, exclude="scripts", override_data=override).run(check=True, timeout=15)
        rendered = app_config.read_text(encoding="utf-8")
        assert json.loads(rendered) == {**metadata, "secret_name": "github-app-key"}
        assert S_IMODE(app_config.stat().st_mode) == 0o600
        assert KEY_CONTENTS not in rendered


@pytest.mark.parametrize("enabled", [True, False], ids=["enabled", "declined"])
def test_noninteractive_init_preserves_github_app_answers(
    cli: ChezmoiCli, tmp_path: Path, metadata: dict[str, str], wsl_env: dict[str, str], *, enabled: bool
) -> None:
    config = tmp_path / "config.toml"
    expected = {"enabled": enabled, **(metadata if enabled else {})}
    config.write_text(
        "[data.openshell.github_app]\n" + "\n".join(f"{key} = {json.dumps(value)}" for key, value in expected.items()),
        encoding="utf-8",
    )
    seeded_data = tomllib.loads(config.read_text(encoding="utf-8"))["data"]
    expected = seeded_data["openshell"]["github_app"]
    override = {**WSL_PLATFORM, **seeded_data}
    result = subprocess.run(
        (
            *cli.execute_template(file=cli.source / ".chezmoi.toml.tmpl", init=True, override_data=override).argv,
            "--stdinisatty=false",
        ),
        capture_output=True,
        text=True,
        timeout=15,
        env={**wsl_env, "CI": "true"},
        check=False,
    )
    assert result.returncode == 0, result.stderr
    data = tomllib.loads(result.stdout)["data"]
    assert data["local"]["bin"]["openshell"]["microvm"] is True
    assert data["openshell"]["github_app"] == expected
    assert "github app" not in (result.stdout + result.stderr).lower()


@pytest.mark.parametrize("enabled", [True, False], ids=["enabled", "declined"])
def test_interactive_init_records_github_app_answer(
    cli: ChezmoiCli, tmp_path: Path, metadata: dict[str, str], wsl_env: dict[str, str], *, enabled: bool
) -> None:
    env = {**wsl_env}
    env.pop("CI", None)
    terminal, stdin = pty.openpty()
    try:
        for answer in (enabled, not enabled):
            expected = {"enabled": answer, **(metadata if answer else {})}
            result = subprocess.run(
                (
                    *replace(cli, no_tty=False)
                    .execute_template(file=cli.source / ".chezmoi.toml.tmpl", init=True, override_data=WSL_PLATFORM)
                    .argv,
                    "--promptBool",
                    f"Set up a GitHub App for OpenShell guest writers={str(answer).lower()}",
                    "--promptString",
                    f"GitHub App client ID={metadata['client_id']}",
                    "--promptString",
                    f"GitHub App installation ID={metadata['installation_id']}",
                    "--promptString",
                    f"Absolute path to the GitHub App private key file={metadata['key_file']}",
                ),
                stdin=stdin,
                capture_output=True,
                text=True,
                timeout=15,
                env=env,
                check=False,
            )
            assert result.returncode == 0, result.stderr
            config = result.stdout
            assert tomllib.loads(config)["data"]["openshell"]["github_app"] == expected, config
            assert KEY_CONTENTS not in config
    finally:
        os.close(stdin)
        os.close(terminal)
