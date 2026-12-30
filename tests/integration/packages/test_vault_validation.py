"""The vault validator is on only on a machine that has its private config file."""

import shutil
import tomllib
from pathlib import Path

import pytest

from chezmoi_cli import ChezmoiCli

CHEZMOI_SOURCE = Path(__file__).resolve().parents[3] / "src/chezmoi"
UNITS = {
    ".config/systemd/user/vault-validation.service",
    ".config/systemd/user/vault-validation.timer",
}


@pytest.fixture
def cli(tmp_path: Path) -> ChezmoiCli:
    source = tmp_path / "source"
    shutil.copytree(CHEZMOI_SOURCE, source, ignore=shutil.ignore_patterns(".chezmoiexternals"))
    destination = tmp_path / "dest"
    destination.mkdir()
    return ChezmoiCli(
        config=tmp_path / "config.toml",
        config_format="toml",
        cache=tmp_path / "cache",
        destination=destination,
        source=source,
        persistent_state=tmp_path / "state.db",
        no_tty=True,
    )


@pytest.mark.parametrize(
    ("os_name", "has_config", "method"),
    [("linux", True, "dotfiles.uv"), ("linux", False, "none"), ("darwin", True, "none")],
)
def test_private_config_file_turns_on_the_validator(cli, tmp_path, monkeypatch, os_name, has_config, method):
    monkeypatch.setenv("CI", "true")
    if has_config:
        config = tmp_path / "dest/.config/vault-validation/config.json"
        config.parent.mkdir(parents=True)
        config.write_text("{}", encoding="utf-8")

    rendered = (
        cli.execute_template(
            file=CHEZMOI_SOURCE / ".chezmoi.toml.tmpl",
            init=True,
            override_data={"chezmoi": {"os": os_name, "arch": "amd64"}},
        )
        .run(check=True, timeout=15)
        .stdout
    )

    assert tomllib.loads(rendered)["data"]["local_bin_tools"]["vault_validation"]["installation_method"] == method


@pytest.mark.parametrize(("method", "managed"), [("dotfiles.uv", UNITS), ("none", set()), (None, set())])
def test_units_follow_the_installation_method(cli, method, managed):
    tool = {} if method is None else {"installation_method": method}
    data = {"chezmoi": {"os": "linux", "arch": "amd64"}, "local_bin_tools": {"vault_validation": tool}}

    paths = cli.managed(override_data=data).run(check=True, timeout=15).stdout.splitlines()

    assert {p for p in paths if "systemd" in p and "environment.d" not in p and p.count("/") > 2} == managed
