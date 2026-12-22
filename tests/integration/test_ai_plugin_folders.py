"""Check authored plugin folders and their native chezmoi lifecycle."""

import json
import re
import shutil
import tomllib
from pathlib import Path
from typing import Any

import pytest

from chezmoi_cli import ChezmoiCli

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
SOURCE_ROOT = REPOSITORY_ROOT / "src/chezmoi"
PLUGINS = Path("dot_local/share/agent-plugins/marketplace/exact_plugins")
MARKETPLACE = Path(".local/share/agent-plugins/marketplace")
MANIFEST_EXTERNAL = ".chezmoiexternals/ai-plugin-manifests.toml.tmpl"
MANIFEST_PATH_DATA = ".chezmoidata/ai/plugin-manifest-paths.toml"
MANIFEST_REMOVALS = "dot_local/share/agent-plugins/.chezmoiremove.tmpl"
MANIFESTS = {
    "claude": ".claude-plugin/plugin.json",
    "codex": ".codex-plugin/plugin.json",
    "cursor": ".cursor-plugin/plugin.json",
    "antigravity": "plugin.json",
}


def _copy_source_files(source: Path, *paths: str) -> None:
    for relative in paths:
        (source / relative).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(SOURCE_ROOT / relative, source / relative)


def copy_authored_marketplace(source: Path) -> None:
    """Stage authored packages with their local external and catalog."""
    _copy_source_files(source, ".chezmoi.toml.tmpl", MANIFEST_EXTERNAL, MANIFEST_REMOVALS)
    for relative in (".chezmoidata/ai", ".chezmoitemplates/ai", str(PLUGINS.parent)):
        shutil.copytree(SOURCE_ROOT / relative, source / relative)
    (source / ".chezmoiignore.tmpl").write_text(
        '**/AGENTS.md\n{{ includeTemplate "ai/plugin-ignore" . }}\n', encoding="utf-8"
    )


def test_base_manifest_generation_for_real_configurations(tmp_path):
    source, destination, config = (tmp_path / name for name in ("source", "destination", "chezmoi.toml"))
    destination.mkdir()
    copy_authored_marketplace(source)
    cli = _chezmoi(source, destination, config)
    cli.init(prompt_defaults=True).run(check=True)
    desktop = config.read_bytes()
    guest = (REPOSITORY_ROOT / "src/openshell/images/shared/sandbox-chezmoi.toml").read_bytes()
    plugins = destination / MARKETPLACE / "plugins"

    def apply(config_bytes: bytes, hosts: set[str]) -> dict[Path, bytes]:
        config.write_bytes(config_bytes)
        cli.apply(exclude=("scripts",)).run(check=True)

        assert (plugins / "code-writing/skills/black-box-testing/SKILL.md").exists()
        expected_packages = {
            "agent-workflows",
            "beads-workflows",
            "code-writing",
            "diataxis",
            "llm-finetuning",
            "openshell",
            "shell-scripting",
            "socrates",
            "writing-guidelines",
        }
        assert {package.name for package in plugins.iterdir()} == expected_packages
        for package in plugins.iterdir():
            assert not (package / ".gitkeep").exists()
            assert {host for host, path in MANIFESTS.items() if (package / path).is_file()} == hosts, package.name
            for host in hosts:
                manifest = _json(package / MANIFESTS[host])
                assert manifest["name"] == package.name
                assert manifest["description"]
                assert re.fullmatch(r"1\.0\.0\+[0-9a-f]{12}", manifest["version"])

        assert cli.diff(exclude=("scripts",)).run(check=True).stdout == ""
        return {path.relative_to(plugins): path.read_bytes() for path in plugins.rglob("*") if path.is_file()}

    desktop_files = apply(desktop, {"claude", "codex", "cursor", "antigravity"})
    assert apply(desktop, {"claude", "codex", "cursor", "antigravity"}) == desktop_files
    guest_files = apply(guest, {"claude", "codex", "antigravity"})
    assert {path: data for path, data in desktop_files.items() if "skills" in path.parts} == {
        path: data for path, data in guest_files.items() if "skills" in path.parts
    }
    assert apply(desktop, {"claude", "codex", "cursor", "antigravity"}) == desktop_files


def _fixture(tmp_path: Path) -> tuple[Path, Path, Path]:
    """Build a source with one shared-folder plugin and one host-subfolder plugin."""
    source, destination = tmp_path / "source", tmp_path / "destination"
    destination.mkdir()
    _copy_source_files(
        source,
        MANIFEST_EXTERNAL,
        MANIFEST_PATH_DATA,
        MANIFEST_REMOVALS,
        ".chezmoiignore.tmpl",
        ".chezmoidata/ai/plugin-bridge.toml",
        ".chezmoiscripts/run_onchange_before_00-agent-plugin-deselect.sh.tmpl",
        ".chezmoiscripts/run_once_before_00-agent-cursor-adopt.sh.tmpl",
        ".chezmoiscripts/run_after_agent-plugin-cursor-local.sh.tmpl",
        ".chezmoitemplates/python/filter-interpreter",
    )
    shutil.copytree(SOURCE_ROOT / ".chezmoitemplates/ai", source / ".chezmoitemplates/ai")
    for relative in ("resolve-interpreter.sh", "skill_filter/cursor_local.py"):
        fixture_file = tmp_path / "python/skill_filter" / relative
        fixture_file.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPOSITORY_ROOT / "src/python/skill_filter" / relative, fixture_file)

    def write(relative: str, text: str) -> None:
        path = source / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    alpha = PLUGINS / "exact_alpha"
    write(f"{alpha}/exact_skills/exact_one/SKILL.md", "# One\n")
    write(f"{alpha}/exact_skills/exact_two/SKILL.md.tmpl", "# {{ .fixture.title }}\n")
    write(".chezmoidata/ai/plugins/alpha.toml", '[ai.plugins.alpha]\ndescription = "Shared folder."\n')

    beta = PLUGINS / "exact_beta"
    for host in ("claude", "codex"):
        write(
            f"{beta}/exact_{host}/exact_dot_{host}-plugin/plugin.json.tmpl",
            f'{{{{ includeTemplate "ai/{host}/plugin-manifest" (dict "name" "beta" "root" . '
            f'"extra" (dict "mcpServers" "./.mcp.json")) -}}}}\n',
        )
        write(f"{beta}/exact_{host}/dot_mcp.json", json.dumps({"mcpServers": {host: {}}}) + "\n")
    write(
        ".chezmoidata/ai/plugins/beta.toml",
        '[ai.plugins.beta]\ndescription = "Host folders."\nauthor = "fixture"\n'
        '[ai.plugins.beta.host_dirs]\nclaude = "claude"\ncodex = "codex"\n',
    )
    config = tmp_path / "chezmoi.toml"
    return source, destination, config


def _config(
    config: Path,
    beta: str = "",
    extra: str = "",
    *,
    beta_hosts: tuple[str, ...] = ("claude", "codex"),
) -> None:
    config.write_text(
        '[data.fixture]\ntitle = "Two"\n'
        '[data.mise.global_tools.bun]\ninstallation_method = "none"\n'
        f"[data.ai.plugin_bridge.capabilities.beta]\nhosts = {json.dumps(beta_hosts)}\n" + beta + extra,
        encoding="utf-8",
    )


def _chezmoi(source: Path, destination: Path, config: Path) -> ChezmoiCli:
    return ChezmoiCli(
        source=source,
        destination=destination,
        config=config,
        cache=destination.parent / "cache",
        persistent_state=destination.parent / "state.boltdb",
        no_tty=True,
    )


def _json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _sources(destination: Path, manifest: str, marketplace: Path = MARKETPLACE) -> dict[str, Any]:
    return {entry["name"]: entry["source"] for entry in _json(destination / marketplace / manifest)["plugins"]}


SECOND_MARKETPLACE = Path(".local/share/agent-plugins/marketplaces/fixture")


def _add_marketplace(source: Path, plugin: str) -> None:
    data = source / ".chezmoidata/ai/fixture-marketplace.toml"
    data.write_text(
        "[ai.plugin_bridge.marketplaces.fixture]\n"
        "authored = true\n"
        'source_type = "generated"\n'
        f'source_locator = "{SECOND_MARKETPLACE.as_posix()}"\n'
        'hosts = ["claude", "cursor"]\n'
        f"[ai.authored_plugins.fixture.{plugin}]\n"
        'description = "Plugin for the second marketplace."\n',
        encoding="utf-8",
    )
    skill = (
        source
        / "dot_local/share/agent-plugins/marketplaces/fixture/exact_plugins"
        / f"exact_{plugin}/exact_skills/exact_fixture/SKILL.md"
    )
    skill.parent.mkdir(parents=True)
    skill.write_text("# Fixture skill\n", encoding="utf-8")


def test_authored_marketplaces_install_only_their_own_plugins(tmp_path):
    source, destination, config = _fixture(tmp_path)
    _add_marketplace(source, "gamma")
    _config(config)
    cli = _chezmoi(source, destination, config)
    cli.apply().run(check=True)

    assert {path.name for path in (destination / MARKETPLACE / "plugins").iterdir()} == {"alpha", "beta"}
    assert {path.name for path in (destination / SECOND_MARKETPLACE / "plugins").iterdir()} == {"gamma"}
    for manifest in (".claude-plugin/marketplace.json", ".cursor-plugin/marketplace.json"):
        assert _json(destination / SECOND_MARKETPLACE / manifest)["name"] == "fixture"
        assert _sources(destination, manifest, SECOND_MARKETPLACE) == {"gamma": "./plugins/gamma"}
    assert not (destination / SECOND_MARKETPLACE / ".agents/plugins/marketplace.json").exists()
    gamma = destination / SECOND_MARKETPLACE / "plugins/gamma"
    assert {host for host, path in MANIFESTS.items() if (gamma / path).is_file()} == {"claude", "cursor"}
    assert _json(gamma / MANIFESTS["claude"])["name"] == "gamma"
    local = destination / ".cursor/plugins/local"
    assert _json(local / "gamma" / MANIFESTS["cursor"])["name"] == "gamma"
    assert _json(local / "alpha" / MANIFESTS["cursor"])["name"] == "alpha"


def test_duplicate_authored_folder_names_are_rejected_before_apply(tmp_path):
    source, destination, config = _fixture(tmp_path)
    _add_marketplace(source, "alpha")
    _config(config)

    result = _chezmoi(source, destination, config).apply().run()

    assert result.returncode != 0
    assert "duplicate" in result.stderr.lower()
    assert "alpha" in result.stderr
    assert list(destination.iterdir()) == []


@pytest.mark.parametrize(
    ("override", "invalid_value"),
    [
        ('[data.ai.plugin_bridge.capabilities.alpha]\nhosts = ["unknown"]\n', 'unknown manifest host "unknown"'),
        ('[data.ai.plugin_manifest_paths]\nunknown = ".unknown-plugin/plugin.json"\n', 'unsupported host "unknown"'),
        ('[data.ai.plugin_manifest_paths]\ncodex = "../plugin.json"\n', "../plugin.json"),
        ('[data.ai.plugin_manifest_paths]\ncursor = ".codex-plugin/plugin.json"\n', ".codex-plugin/plugin.json"),
        ('[data.ai.plugins.alpha.host_dirs]\ncursor = "missing"\n', "ai.plugins.alpha.host_dirs.cursor"),
    ],
    ids=["unknown-host", "unknown-host-mapping", "outside-package", "duplicate-output", "missing-package"],
)
def test_invalid_manifest_catalog_is_rejected_before_apply(tmp_path, override, invalid_value):
    source, destination, config = _fixture(tmp_path)
    _config(config, extra=override)

    result = _chezmoi(source, destination, config).apply().run()

    assert result.returncode != 0
    assert invalid_value in result.stderr
    assert list(destination.iterdir()) == []


def test_plugin_folders_converge_through_native_apply(tmp_path):
    source, destination, config = _fixture(tmp_path)
    _config(config)
    plugins = destination / MARKETPLACE / "plugins"

    cli = _chezmoi(source, destination, config)
    native = source / PLUGINS / "exact_alpha/exact_dot_claude-plugin/plugin.json.tmpl"
    native.parent.mkdir()
    native.write_text(
        '{{ includeTemplate "ai/claude/plugin-manifest" (dict "name" "alpha" "root" .) -}}\n',
        encoding="utf-8",
    )
    cli.apply().run(check=True)
    alpha = _json(plugins / "alpha/.claude-plugin/plugin.json")

    # The generator takes over the existing manifest without changing its bytes.
    prior = (plugins / "alpha/.claude-plugin/plugin.json").read_bytes()
    shutil.rmtree(native.parent)
    cli.apply().run(check=True)
    assert (plugins / "alpha/.claude-plugin/plugin.json").read_bytes() == prior
    assert alpha["skills"] == "./skills"
    assert alpha["author"] == {"name": cli.execute_template("{{ .chezmoi.username }}").run(check=True).stdout}
    assert (plugins / "alpha/skills/two/SKILL.md").read_text() == "# Two\n"
    assert _json(plugins / "alpha/.codex-plugin/plugin.json")["interface"]["capabilities"] == ["one", "two"]
    beta = _json(plugins / "beta/claude/.claude-plugin/plugin.json")
    assert beta["mcpServers"] == "./.mcp.json"
    assert "skills" not in beta
    assert not (plugins / "beta/.cursor-plugin/plugin.json").exists()
    # Cursor loads plugins only from ~/.cursor/plugins/local/<name>/.
    cursor_local = destination / ".cursor/plugins/local"
    assert _json(cursor_local / "alpha/.cursor-plugin/plugin.json")["name"] == "alpha"
    assert (cursor_local / "alpha/skills/two/SKILL.md").read_text() == "# Two\n"
    assert not (cursor_local / "beta").exists()
    assert _sources(destination, ".claude-plugin/marketplace.json") == {
        "alpha": "./plugins/alpha",
        "beta": "./plugins/beta/claude",
    }
    assert _sources(destination, ".agents/plugins/marketplace.json")["beta"]["path"] == "./plugins/beta/codex"
    assert _sources(destination, ".cursor-plugin/marketplace.json") == {"alpha": "./plugins/alpha"}
    assert cli.diff(exclude=("scripts",)).run(check=True).stdout == ""

    _config(config, extra='[data.ai.plugin_bridge.capabilities.alpha]\nhosts = ["claude", "codex", "antigravity"]\n')
    cli.apply().run(check=True)
    assert {host for host, path in MANIFESTS.items() if (plugins / "alpha" / path).is_file()} == {
        "claude",
        "codex",
        "antigravity",
    }
    assert (plugins / "alpha/skills/one/SKILL.md").read_text(encoding="utf-8") == "# One\n"
    assert (plugins / "alpha/skills/two/SKILL.md").read_text(encoding="utf-8") == "# Two\n"
    assert not (cursor_local / "alpha").exists()

    _config(config)
    cli.apply().run(check=True)
    assert _json(plugins / "alpha/.claude-plugin/plugin.json") == alpha
    (cursor_local / "alpha/skills/two/SKILL.md").unlink()
    cli.apply().run(check=True)
    assert (cursor_local / "alpha/skills/two/SKILL.md").read_text() == "# Two\n"

    # A bytecode cache stays in an exact_ folder, and an undeployed README does not change the version.
    cache = plugins / "alpha/skills/two/__pycache__"
    cache.mkdir()
    (cache / "x.pyc").write_bytes(b"bytecode")
    (source / PLUGINS / "exact_alpha/README.md").write_text("# Alpha\n")
    cli.apply().run(check=True)
    assert (cache / "x.pyc").read_bytes() == b"bytecode"
    assert not (plugins / "alpha/README.md").exists()
    assert _json(plugins / "alpha/.claude-plugin/plugin.json")["version"] == alpha["version"]

    version = alpha["version"]
    metadata = source / PLUGINS / "exact_alpha/exact_skills/exact_one/exact_agents/openai.yaml"
    metadata.parent.mkdir()
    metadata.write_text('interface:\n  display_name: "First skill"\n')
    cli.apply().run(check=True)
    assert (plugins / "alpha/skills/one/agents/openai.yaml").read_text() == metadata.read_text()
    assert _json(plugins / "alpha/.codex-plugin/plugin.json")["interface"]["capabilities"] == ["one", "two"]
    assert _json(plugins / "alpha/.claude-plugin/plugin.json")["version"] != version

    version = _json(plugins / "alpha/.claude-plugin/plugin.json")["version"]
    (source / PLUGINS / "exact_alpha/exact_skills/exact_one/SKILL.md").write_text("# One, edited\n")
    cli.apply().run(check=True)
    assert (plugins / "alpha/skills/one/SKILL.md").read_text() == "# One, edited\n"
    assert (cursor_local / "alpha/skills/one/SKILL.md").read_text() == "# One, edited\n"
    assert _json(plugins / "alpha/.claude-plugin/plugin.json")["version"] != version

    _config(
        config,
        extra='[data.ai.plugin_bridge.capabilities.alpha]\nhosts = ["claude", "codex"]\n'
        '[data.ai.plugin_bridge.capabilities.alpha.skills]\none = "absent"\n',
    )
    cli.apply().run(check=True)
    assert not (plugins / "alpha/skills/one").exists()
    assert not (plugins / "alpha/.cursor-plugin/plugin.json").exists()
    assert _json(plugins / "alpha/.codex-plugin/plugin.json")["interface"]["capabilities"] == ["two"]
    assert _sources(destination, ".cursor-plugin/marketplace.json") == {}
    assert not (cursor_local / "alpha").exists()

    # Selecting the skill again restores it without a prompt; disabling beta removes its folder.
    _config(config, beta="enabled = false\n")
    cli.apply().run(check=True)
    assert (plugins / "alpha/skills/one/SKILL.md").read_text() == "# One, edited\n"
    assert (cursor_local / "alpha/skills/one/SKILL.md").read_text() == "# One, edited\n"
    assert not (plugins / "beta").exists()
    assert set(_sources(destination, ".claude-plugin/marketplace.json")) == {"alpha"}

    manual = cursor_local / "manual/.cursor-plugin/plugin.json"
    manual.parent.mkdir(parents=True)
    manual_manifest = {"name": "manual", "description": "Manual plugin.", "version": "1.0.0"}
    manual.write_text(json.dumps(manual_manifest), encoding="utf-8")
    shutil.rmtree(source / PLUGINS / "exact_alpha")
    removal = cli.apply().run(check=True)
    assert not (plugins / "alpha").exists()
    assert not (cursor_local / "alpha").exists()
    assert _json(manual) == manual_manifest
    assert f"Unowned Cursor plugin {cursor_local / 'manual'}" in removal.stderr
    assert _sources(destination, ".claude-plugin/marketplace.json") == {}
    assert cli.diff(exclude=("scripts",)).run(check=True).stdout == ""


def test_cursor_installs_the_selected_host_folder_at_the_plugin_root(tmp_path):
    source, destination, config = _fixture(tmp_path)
    alpha = source / PLUGINS / "exact_alpha"
    cursor = alpha / "exact_cursor"
    manifest = {"name": "alpha", "description": "Cursor variant.", "version": "1.0.0"}
    (cursor / "exact_dot_cursor-plugin").mkdir(parents=True)
    (cursor / "exact_dot_cursor-plugin/plugin.json").write_text(json.dumps(manifest), encoding="utf-8")
    (cursor / "exact_skills/exact_variant").mkdir(parents=True)
    (cursor / "exact_skills/exact_variant/SKILL.md.tmpl").write_text(
        "# Cursor {{ .fixture.title }}\n", encoding="utf-8"
    )
    _config(config, extra='[data.ai.plugins.alpha.host_dirs]\ncursor = "cursor"\n')

    cli = _chezmoi(source, destination, config)
    cli.apply().run(check=True)

    installed = destination / ".cursor/plugins/local/alpha"
    assert _json(installed / ".cursor-plugin/plugin.json") == manifest
    assert not (installed / "cursor").exists()
    assert {path.name for path in (installed / "skills").iterdir()} == {"variant"}
    assert (installed / "skills/variant/SKILL.md").read_text(encoding="utf-8") == "# Cursor Two\n"
    assert _sources(destination, ".cursor-plugin/marketplace.json") == {"alpha": "./plugins/alpha/cursor"}
    assert cli.diff(exclude=("scripts",)).run(check=True).stdout == ""


def test_cursor_preserves_a_manual_plugin_with_the_same_name(tmp_path):
    source, destination, config = _fixture(tmp_path)
    _config(config)
    local = destination / ".cursor/plugins/local/alpha"
    manifest = local / ".cursor-plugin/plugin.json"
    manifest.parent.mkdir(parents=True)
    manual_manifest = '{"name":"alpha","description":"Manual plugin.","version":"3.0.0"}\n'
    manifest.write_text(manual_manifest, encoding="utf-8")
    (local / "README.md").write_text("# Manual plugin\n", encoding="utf-8")
    cli = _chezmoi(source, destination, config)

    cli.apply().run(check=True)
    assert _sources(destination, ".cursor-plugin/marketplace.json") == {"alpha": "./plugins/alpha"}
    assert manifest.read_text(encoding="utf-8") == manual_manifest
    assert (local / "README.md").read_text(encoding="utf-8") == "# Manual plugin\n"
    assert not (local / "skills").exists()

    shutil.rmtree(source / PLUGINS / "exact_alpha")
    cli.apply().run(check=True)
    assert _sources(destination, ".cursor-plugin/marketplace.json") == {}
    assert manifest.read_text(encoding="utf-8") == manual_manifest
    assert (local / "README.md").read_text(encoding="utf-8") == "# Manual plugin\n"


def test_cursor_does_not_report_an_upstream_plugin_as_unowned(tmp_path):
    source, destination, config = _fixture(tmp_path)
    _config(
        config,
        extra='[data.ai.plugins.upstream]\ninstallation_method = "chezmoi_external"\n'
        'path = ".local/share/fixture-upstream"\n'
        '[data.ai.plugin_bridge.capabilities.upstream]\nhosts = ["cursor"]\n',
    )
    installed = destination / ".cursor/plugins/local/upstream"
    installed.mkdir(parents=True)

    result = _chezmoi(source, destination, config).apply().run(check=True)

    assert "Unowned Cursor plugin" not in result.stderr
    assert installed.is_dir()


@pytest.mark.parametrize("source_change", ["edit", "remove"])
def test_cursor_updates_a_legacy_copy_when_the_source_changes(tmp_path, source_change):
    source, destination, config = _fixture(tmp_path)
    _config(config)
    cli = _chezmoi(source, destination, config)
    cli.apply(exclude=("scripts",)).run(check=True)
    package = destination / MARKETPLACE / "plugins/alpha"
    local = destination / ".cursor/plugins/local/alpha"
    shutil.copytree(package, local)
    local_skill = local / "skills/one/SKILL.md"
    assert local_skill.read_text(encoding="utf-8") == "# One\n"

    authored = source / PLUGINS / "exact_alpha"
    if source_change == "edit":
        (authored / "exact_skills/exact_one/SKILL.md").write_text("# Changed skill\n", encoding="utf-8")
    else:
        shutil.rmtree(authored)

    cli.apply().run(check=True)

    if source_change == "edit":
        assert local_skill.read_text(encoding="utf-8") == "# Changed skill\n"
    else:
        assert not local.exists()


def test_antigravity_renders_a_manifest_in_the_selected_host_folder(tmp_path):
    source, destination, config = _fixture(tmp_path)
    agy = source / PLUGINS / "exact_beta/exact_agy"
    (agy / "exact_skills/exact_variant").mkdir(parents=True)
    (agy / "exact_skills/exact_variant/SKILL.md").write_text("# Antigravity variant\n", encoding="utf-8")
    _config(
        config,
        beta_hosts=("claude", "codex", "antigravity"),
        extra='[data.ai.plugins.beta.host_dirs]\nantigravity = "agy"\n'
        '[data.local.bin.agy]\ninstallation_method = "preinstalled"\n',
    )

    cli = _chezmoi(source, destination, config)
    cli.apply().run(check=True)

    installed = destination / MARKETPLACE / "plugins/beta/agy"
    manifest = _json(installed / "plugin.json")
    assert manifest["name"] == "beta"
    assert re.fullmatch(r"1\.0\.0\+[0-9a-f]{12}", manifest["version"])
    assert (installed / "skills/variant/SKILL.md").read_text(encoding="utf-8") == "# Antigravity variant\n"
    assert cli.diff(exclude=("scripts",)).run(check=True).stdout == ""


def test_external_skills_render_for_each_selected_host_package(tmp_path):
    source, destination, config = _fixture(tmp_path)
    (source / PLUGINS / "exact_alpha/exact_cursor").mkdir()
    _config(config, extra='[data.ai.plugins.alpha.host_dirs]\ncursor = "cursor"\n')

    skill_data = source / ".chezmoidata/ai/skills/fixture.toml"
    skill_data.parent.mkdir()
    skill_data.write_text(
        '[ai.skills.external.fixture]\nplugin = "alpha"\nurl = "https://example.invalid/fixture.tar.gz"\n'
        'ref = "0123456789abcdef0123456789abcdef01234567"\n'
        'sha256 = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"\n'
        '[ai.skills.external.fixture.skills]\nportable = "present"\ncursor-only = "cursor"\n',
        encoding="utf-8",
    )
    cli = _chezmoi(source, destination, config)
    rendered = cli.execute_template(file=SOURCE_ROOT / ".chezmoiexternals/ai-skills.toml.tmpl").run(check=True).stdout

    shared = MARKETPLACE / "plugins/alpha/skills"
    variant = MARKETPLACE / "plugins/alpha/cursor/skills"
    assert set(tomllib.loads(rendered)) == {
        str(shared / "portable"),
        str(variant / "portable"),
        str(variant / "cursor-only"),
    }
