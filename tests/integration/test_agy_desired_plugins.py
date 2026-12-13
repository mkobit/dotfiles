"""Check that the agy plugin bridge desires exactly the plugins that chezmoi renders for it."""

import json
import os
from pathlib import Path

import pytest
from test_ai_plugin_folders import copy_authored_marketplace

from chezmoi_cli import ChezmoiCli
from skill_filter import plugin_bridge

AGENT_PLUGINS = ".local/share/agent-plugins"
AGY_MANIFESTS = ("plugin.json", ".antigravity-plugin/plugin.json")


def _chezmoi_cli(tmp_path: Path, config_name: str = "chezmoi.json") -> ChezmoiCli:
    destination = tmp_path / "destination"
    destination.mkdir(exist_ok=True)
    source = tmp_path / "source"
    copy_authored_marketplace(source)
    return ChezmoiCli(
        config=tmp_path / config_name,
        source=source,
        destination=destination,
        cache=tmp_path / "cache",
        persistent_state=tmp_path / "state.boltdb",
        no_tty=True,
    )


def _agy_manifest(plugin_dir: Path) -> dict:
    manifests = [plugin_dir / name for name in AGY_MANIFESTS if (plugin_dir / name).is_file()]
    assert len(manifests) == 1, f"{plugin_dir.name}: expected one agy manifest, found {manifests}"
    manifest = json.loads(manifests[0].read_text(encoding="utf-8"))
    assert isinstance(manifest.get("name"), str) and manifest["name"], plugin_dir.name
    assert isinstance(manifest.get("version"), str) and manifest["version"], plugin_dir.name
    return manifest


def test_agy_desired_set_matches_the_rendered_plugins(tmp_path):
    config = {"data": {"local": {"bin": {"agy": {"installation_method": "preinstalled"}}}}}
    (tmp_path / "chezmoi.json").write_text(json.dumps(config), encoding="utf-8")
    destination = tmp_path / "destination"
    (destination / AGENT_PLUGINS).mkdir(parents=True)

    cli = _chezmoi_cli(tmp_path)

    cli.apply(destination / AGENT_PLUGINS, exclude=("scripts",)).run(check=True)

    authored = json.loads(cli.execute_template('{{ includeTemplate "ai/authored-plugins" . }}').run(check=True).stdout)
    expected = {name for name, plugin in authored.items() if plugin["enabled"]}
    marketplace_plugins = destination / AGENT_PLUGINS / "marketplace/plugins"
    for name in expected:
        assert _agy_manifest(marketplace_plugins / name)["name"] == name
    assert expected, "no authored plugin is enabled"

    bridge = json.loads(cli.execute_template('{{ includeTemplate "ai/plugin-bridge" . }}').run(check=True).stdout)
    assert bridge["cli_hosts"] == ["antigravity"]
    desired = plugin_bridge._desired_agy_plugins(
        bridge["marketplaces"],
        destination,
        {(plugin["marketplace"], name): plugin for name, plugin in bridge["capabilities"].items()},
    )
    assert set(desired) == expected
    for name, (_, plugin_dir, version) in desired.items():
        assert version == _agy_manifest(plugin_dir)["version"], name


@pytest.mark.parametrize("choice", [None, "false", "true"], ids=["default", "opt-out", "opt-in"])
def test_obsidian_connector_uses_the_local_chezmoi_package(tmp_path, choice):
    cli = _chezmoi_cli(tmp_path, "chezmoi.toml")
    env = {**os.environ, "CI": "1"}
    env.pop("CHEZMOI_INSTALL_OBSIDIAN_SKILLS", None)
    if choice is not None:
        env["CHEZMOI_INSTALL_OBSIDIAN_SKILLS"] = choice
    cli.init(prompt_defaults=True).run(env=env, check=True)

    destination = tmp_path / "destination"
    package = destination / AGENT_PLUGINS / "marketplaces/obsidian-skills/plugins/obsidian"
    # Stage a manifest where the chezmoi external extracts the pinned package.
    manifest = package / ".antigravity-plugin/plugin.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text('{"name": "obsidian", "version": "1.2.3"}', encoding="utf-8")

    bridge = json.loads(cli.execute_template('{{ includeTemplate "ai/plugin-bridge" . }}').run(check=True).stdout)
    assert bridge["cli_hosts"] == ["antigravity"]
    desired = plugin_bridge._desired_agy_plugins(
        bridge["marketplaces"],
        destination,
        {(plugin["marketplace"], name): plugin for name, plugin in bridge["capabilities"].items()},
    )
    if choice == "true":
        hosts = {"claude", "codex", "antigravity"}
        assert set(bridge["capabilities"]["obsidian"]["hosts"]) == hosts
        assert set(bridge["marketplaces"]["obsidian-skills"]["hosts"]) == hosts
        assert desired["obsidian"] == ("obsidian-skills", package, "1.2.3")
    else:
        assert "obsidian" not in bridge["capabilities"]
        assert "obsidian-skills" not in bridge["marketplaces"]
        assert "obsidian" not in desired
