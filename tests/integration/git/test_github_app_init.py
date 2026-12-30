"""Chezmoi integration for the GitHub App setup."""

import json
import os
import pty
import shutil
import subprocess
import tomllib
from collections.abc import Iterator, Mapping
from dataclasses import replace
from pathlib import Path
from stat import S_IMODE

import pytest

from chezmoi_cli import ChezmoiCli

CHEZMOI_SOURCE = Path(__file__).resolve().parents[3] / "src" / "chezmoi"
CONFIG_TEMPLATE = CHEZMOI_SOURCE / ".chezmoi.toml.tmpl"
APP_CONFIG = ".config/github-apps/mkobit-agent-dev.json"
PLATFORM = {"chezmoi": {"os": "linux", "arch": "amd64"}}
KEY_CONTENTS = "Private key test contents"


def _app_data(app: Mapping[str, object]) -> dict[str, object]:
    return {"ai": {"agents": {"sandboxes": {"sbx": {"github_app": app}}}}}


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
def terminal() -> Iterator[int]:
    controller, terminal = pty.openpty()
    yield terminal
    os.close(terminal)
    os.close(controller)


@pytest.mark.parametrize(("opted_in", "managed_app"), [(True, True), (False, False), (None, False)])
def test_github_app_managed_target(
    cli: ChezmoiCli, tmp_path: Path, metadata: dict[str, str], *, opted_in: bool | None, managed_app: bool
) -> None:
    override: dict[str, object] = {} if opted_in is None else _app_data({"enabled": opted_in, **metadata})

    managed = set(cli.managed(override_data=override).run(check=True, timeout=15).stdout.splitlines())
    assert (APP_CONFIG in managed) is managed_app

    if managed_app:
        app_config = tmp_path / "dest" / APP_CONFIG
        app_config.parent.mkdir(parents=True)
        cli.apply(app_config, exclude="scripts", override_data=override).run(check=True, timeout=15)
        rendered = app_config.read_text(encoding="utf-8")
        assert json.loads(rendered) == metadata
        assert S_IMODE(app_config.stat().st_mode) == 0o600
        assert KEY_CONTENTS not in rendered


@pytest.mark.parametrize("enabled", [True, False], ids=["enabled", "declined"])
def test_noninteractive_init_preserves_github_app_answers(
    cli: ChezmoiCli, metadata: dict[str, str], *, enabled: bool
) -> None:
    expected = {"enabled": enabled, **(metadata if enabled else {})}
    result = cli.execute_template(
        file=CONFIG_TEMPLATE,
        init=True,
        override_data={**PLATFORM, **_app_data(expected)},
    ).run(stdin=subprocess.DEVNULL, env={**os.environ, "CI": "true"}, timeout=15)
    assert result.returncode == 0, result.stderr
    assert tomllib.loads(result.stdout)["data"]["ai"]["agents"]["sandboxes"]["sbx"]["github_app"] == expected
    assert "github app" not in (result.stdout + result.stderr).lower()


@pytest.mark.parametrize("enabled", [True, False], ids=["enabled", "declined"])
def test_interactive_init_records_github_app_answer(
    cli: ChezmoiCli, metadata: dict[str, str], terminal: int, *, enabled: bool
) -> None:
    result = (
        replace(cli, no_tty=False)
        .execute_template(
            file=CONFIG_TEMPLATE,
            init=True,
            prompt_bool={"Set up a GitHub App for sandbox guests": enabled},
            prompt_string={
                "GitHub App client ID": metadata["client_id"],
                "GitHub App installation ID": metadata["installation_id"],
                "Absolute path to the GitHub App private key file": metadata["key_file"],
            },
            override_data=PLATFORM,
        )
        .run(stdin=terminal, env={key: value for key, value in os.environ.items() if key != "CI"}, timeout=15)
    )
    assert result.returncode == 0, result.stderr
    expected = {"enabled": enabled, **(metadata if enabled else {})}
    assert tomllib.loads(result.stdout)["data"]["ai"]["agents"]["sandboxes"]["sbx"]["github_app"] == expected
    assert KEY_CONTENTS not in result.stdout
