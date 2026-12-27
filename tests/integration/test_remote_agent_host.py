"""Opt-in WSL host setup for remote agents."""

import json
import os
import shutil
import tomllib
from pathlib import Path

import pytest

from chezmoi_cli import ChezmoiCli

CHEZMOI_SOURCE = Path(__file__).resolve().parents[2] / "src" / "chezmoi"
UNIT = ".config/systemd/user/claude-remote-control.service"
ENABLE_LINK = ".config/systemd/user/default.target.wants/claude-remote-control.service"
WSL_KERNEL = "6.18.33-microsoft-standard-WSL2"


@pytest.fixture
def cli(tmp_path: Path) -> ChezmoiCli:
    executable = shutil.which("chezmoi")
    assert executable is not None
    source = tmp_path / "source"
    shutil.copytree(CHEZMOI_SOURCE, source, ignore=shutil.ignore_patterns(".chezmoiexternals"))
    destination = tmp_path / "home"
    destination.mkdir()
    return ChezmoiCli(
        executable=executable,
        config="/dev/null",
        config_format="toml",
        source=source,
        destination=destination,
        persistent_state=tmp_path / "state.db",
        no_tty=True,
    )


def _run(invocation) -> str:
    result = invocation.run(env={**os.environ, "CI": "1"}, timeout=30)
    assert result.returncode == 0, result.stderr
    return result.stdout


def _data(*, enabled: bool, kernel: str = WSL_KERNEL) -> str:
    return json.dumps(
        {
            "chezmoi": {"os": "linux", "arch": "amd64", "kernel": {"osrelease": kernel}},
            "remote_agent_host": {"enabled": enabled, "directory": "/srv/example repo"},
        }
    )


@pytest.mark.parametrize("enabled", [True, False])
def test_opt_in_controls_deployed_state(cli: ChezmoiCli, tmp_path: Path, *, enabled: bool) -> None:
    data = _data(enabled=enabled)
    managed = _run(cli.managed(override_data=data)).splitlines()
    assert {UNIT, ENABLE_LINK}.intersection(managed) == ({UNIT, ENABLE_LINK} if enabled else set())
    wslconfig = _run(cli.execute_template('{{ template "wsl/wslconfig" . }}', override_data=data))
    assert ("instanceIdleTimeout=-1" in wslconfig) is enabled

    if enabled:
        home = tmp_path / "home"
        (home / ".config").mkdir()
        _run(cli.apply(home / ".config/systemd", exclude="scripts", override_data=data))
        assert (home / ENABLE_LINK).resolve() == (home / UNIT).resolve()
        unit = (home / UNIT).read_text(encoding="utf-8")
        assert "WorkingDirectory=/srv/example repo\n" in unit
        assert "bypass" not in unit


@pytest.mark.parametrize(
    ("kernel", "saved", "expected"),
    [(WSL_KERNEL, True, True), (WSL_KERNEL, False, False), ("6.12.0-generic", True, False)],
)
def test_non_interactive_init_keeps_the_choice(cli: ChezmoiCli, kernel: str, *, saved: bool, expected: bool) -> None:
    rendered = _run(
        cli.execute_template(
            file=CHEZMOI_SOURCE / ".chezmoi.toml.tmpl", init=True, override_data=_data(enabled=saved, kernel=kernel)
        )
    )
    host = tomllib.loads(rendered)["data"]["remote_agent_host"]
    assert host == {"enabled": expected, "directory": "/srv/example repo"}
