"""Check the installed Pi executable and configured settings."""

import json
import os
import shlex
import tomllib
from pathlib import Path

import pytest
from chezmoi_test_data import required_installation_method

from chezmoi_cli import ChezmoiCli

pi_enabled = pytest.mark.chezmoi_installation("local.bin.pi", methods={"github_releases", "existing"})


@pytest.fixture
def pi_binary(host, chezmoi_dest, chezmoi_data):
    if required_installation_method(chezmoi_data, "local.bin.pi") == "github_releases":
        return str(chezmoi_dest / ".local/bin/pi")
    result = host.run("command -v pi")
    assert result.rc == 0, f"Pi is not on PATH.\nstderr: {result.stderr}"
    return result.stdout.strip()


@pytest.mark.integration
@pi_enabled
@pytest.mark.parametrize("check", ["file", "executable"])
def test_pi_executable(host, pi_binary, check):
    binary = host.file(pi_binary)
    if check == "file":
        assert binary.is_file, f"{pi_binary} is not a file"
    else:
        assert binary.mode & 0o111, f"{pi_binary} is not executable"


@pytest.mark.integration
@pi_enabled
def test_pi_version(host, pi_binary, chezmoi_data):
    result = host.run(f"{shlex.quote(pi_binary)} --version")
    assert result.rc == 0, f"Pi --version failed.\nstderr: {result.stderr}"
    version = result.stdout.strip()
    assert version, "Pi --version returned no version"
    if required_installation_method(chezmoi_data, "local.bin.pi") == "github_releases":
        assert version == chezmoi_data["bin"]["pi"]["version"]


@pytest.mark.integration
@pi_enabled
def test_pi_configured_settings(host, chezmoi_dest, chezmoi_data):
    target = host.file(str(chezmoi_dest / ".pi/agent/settings.json"))
    settings = json.loads(target.content_string)
    configured = chezmoi_data.get("pi", {}).get("settings", {})
    assert {key: value for key, value in settings.items() if key in configured} == configured


@pytest.mark.integration
@pytest.mark.chezmoi_installation("local.bin.pi", methods={"none"})
def test_pi_disabled_settings_absent(host, chezmoi_dest):
    assert not host.file(str(chezmoi_dest / ".pi/agent/settings.json")).exists


@pytest.mark.parametrize(
    ("override_data", "expected_lines", "unexpected_lines"),
    [
        (
            "{}",
            [],
            ["export PI_OFFLINE=1", "export PI_SKIP_VERSION_CHECK=1"],
        ),
        (
            '{"pi":{"offline":true}}',
            ["export PI_OFFLINE=1"],
            ["export PI_SKIP_VERSION_CHECK=1"],
        ),
        (
            '{"pi":{"skip_version_check":true}}',
            ["export PI_SKIP_VERSION_CHECK=1"],
            ["export PI_OFFLINE=1"],
        ),
        (
            '{"pi":{"offline":true,"skip_version_check":true}}',
            ["export PI_OFFLINE=1", "export PI_SKIP_VERSION_CHECK=1"],
            [],
        ),
    ],
)
def test_shell_telemetry_gates_pi_env_exports(override_data, expected_lines, unexpected_lines):
    source = Path.cwd() / "src/chezmoi"
    result = (
        ChezmoiCli(config="/dev/null", config_format="toml", source=source)
        .execute_template(override_data=override_data)
        .run(input='{{ template "shell/telemetry.sh" . }}')
    )
    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()
    for line in expected_lines:
        assert line in lines
    for line in unexpected_lines:
        assert line not in lines


def test_base_chezmoi_config_disables_pi_telemetry_and_public_sharing(tmp_path):
    template = Path.cwd() / "src/chezmoi/.chezmoi.toml.tmpl"
    source = tmp_path / "source"
    source.mkdir()
    (source / ".chezmoi.toml.tmpl").write_text(template.read_text())
    config = tmp_path / "chezmoi.toml"
    result = (
        ChezmoiCli(
            config=config,
            config_format="toml",
            source=source,
            destination=tmp_path / "dest",
            cache=tmp_path / "cache",
            persistent_state=tmp_path / "state.db",
        )
        .init(no_tty=True)
        .run(env={**os.environ, "CI": "true"})
    )
    assert result.returncode == 0, result.stderr
    pi_data = tomllib.loads(config.read_text())["data"]["pi"]
    assert pi_data["offline"] is True
    assert pi_data["skip_version_check"] is True
    assert pi_data["settings"] == {
        "cacheWarming": "off",
        "enableAnalytics": False,
        "sessionShareDestination": "radius",
    }


def test_pi_settings_modifier_merges_privacy_defaults():
    template = Path.cwd() / "src/chezmoi/dot_pi/agent/modify_settings.json"
    override_data = json.dumps(
        {
            "pi": {
                "settings": {
                    "cacheWarming": "off",
                    "enableAnalytics": False,
                    "sessionShareDestination": "radius",
                }
            }
        }
    )
    result = (
        ChezmoiCli(config="/dev/null", config_format="toml", source=Path.cwd())
        .execute_template(file=template, with_stdin=True, override_data=override_data)
        .run(input='{"theme":"dark","enableAnalytics":true}\n')
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {
        "theme": "dark",
        "cacheWarming": "off",
        "enableAnalytics": False,
        "sessionShareDestination": "radius",
    }
