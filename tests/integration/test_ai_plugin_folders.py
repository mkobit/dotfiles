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
DEFAULT_HOSTS = ("claude", "codex", "cursor")


def _data(source: Path) -> dict[str, Any]:
    """Merge the TOML data files under source/.chezmoidata one level deep, like chezmoi."""
    merged: dict[str, Any] = {}
    for path in sorted((source / ".chezmoidata").rglob("*.toml")):
        stack = [(merged, tomllib.loads(path.read_text(encoding="utf-8")))]
        while stack:
            target, values = stack.pop()
            for key, value in values.items():
                if isinstance(value, dict):
                    stack.append((target.setdefault(key, {}), value))
                else:
                    target[key] = value
    return merged


def plugin_shape_errors(source: Path, hosts: dict[str, list[str]]) -> list[str]:
    """Return shape errors for every plugin folder under source.

    Each selected host needs its manifest in the host package, which is the plugin
    folder or the host_dirs subfolder. Each package needs a skills/ folder or other
    content, and each skill needs SKILL.md or SKILL.md.tmpl.
    """
    errors = []
    data = _data(source)
    for folder in sorted((source / PLUGINS).glob("exact_*")):
        name = folder.name.removeprefix("exact_")
        identity = data.get("ai", {}).get("plugins", {}).get(name)
        if not identity or not identity.get("description"):
            errors.append(f"{name}: missing ai.plugins.{name}.description")
            continue
        host_dirs = identity.get("host_dirs", {})
        for host in hosts.get(name, DEFAULT_HOSTS):
            package = folder / f"exact_{host_dirs[host]}" if host in host_dirs else folder
            if not (package / f"exact_dot_{host}-plugin/plugin.json.tmpl").is_file():
                errors.append(f"{name}: missing {host} manifest in {package.relative_to(folder)}")
            content = [path for path in package.iterdir() if not re.fullmatch(r"exact_dot_[a-z]+-plugin", path.name)]
            if not content:
                errors.append(f"{name}: {host} package has no skills/ folder or other content")
            errors.extend(
                f"{name}: {skill.name} has no SKILL.md"
                for skill in sorted((package / "exact_skills").glob("exact_*"))
                if not any((skill / f).is_file() for f in ("SKILL.md", "SKILL.md.tmpl"))
            )
    return errors


def test_every_base_plugin_folder_has_the_shape_of_its_hosts():
    bridge = _data(SOURCE_ROOT)["ai"]["plugin_bridge"]["capabilities"]
    hosts = {name: value["hosts"] for name, value in bridge.items() if "hosts" in value}
    assert (SOURCE_ROOT / PLUGINS / "exact_mkobit-dotfiles").is_dir()
    assert plugin_shape_errors(SOURCE_ROOT, hosts) == []


def _fixture(tmp_path: Path) -> tuple[Path, Path, Path]:
    """Build a source with one shared-folder plugin and one host-subfolder plugin."""
    source, destination = tmp_path / "source", tmp_path / "destination"
    destination.mkdir()
    for relative in (
        ".chezmoiignore.tmpl",
        ".chezmoidata/ai/plugin-bridge.toml",
        ".chezmoiscripts/run_onchange_before_00-agent-plugin-deselect.sh.tmpl",
        ".chezmoiscripts/run_once_before_00-agent-cursor-adopt.sh.tmpl",
        ".chezmoiscripts/run_after_agent-plugin-cursor-local.sh.tmpl",
        ".chezmoitemplates/python/filter-interpreter",
        "dot_local/share/agent-plugins/marketplace/dot_claude-plugin/marketplace.json.tmpl",
        "dot_local/share/agent-plugins/marketplace/dot_agents/plugins/marketplace.json.tmpl",
        "dot_local/share/agent-plugins/marketplace/dot_cursor-plugin/marketplace.json.tmpl",
    ):
        (source / relative).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(SOURCE_ROOT / relative, source / relative)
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
    for host in DEFAULT_HOSTS:
        write(
            f"{alpha}/exact_dot_{host}-plugin/plugin.json.tmpl",
            f'{{{{ includeTemplate "ai/{host}/plugin-manifest" (dict "name" "alpha" "root" .) -}}}}\n',
        )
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


def _sources(destination: Path, manifest: str) -> dict[str, Any]:
    return {entry["name"]: entry["source"] for entry in _json(destination / MARKETPLACE / manifest)["plugins"]}


def test_plugin_folders_converge_through_native_apply(tmp_path):
    source, destination, config = _fixture(tmp_path)
    _config(config)
    assert plugin_shape_errors(source, {"beta": ["claude", "codex"]}) == []
    plugins = destination / MARKETPLACE / "plugins"

    cli = _chezmoi(source, destination, config)
    cli.apply().run(check=True)
    alpha = _json(plugins / "alpha/.claude-plugin/plugin.json")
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
    cli.apply().run(check=True)
    assert not (plugins / "alpha").exists()
    assert not (cursor_local / "alpha").exists()
    assert _json(manual) == manual_manifest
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
    shutil.rmtree(alpha / "exact_dot_cursor-plugin")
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
    (agy / "plugin.json.tmpl").write_text(
        '{{ includeTemplate "ai/agy/plugin-manifest" (dict "name" "beta" "root" .) -}}\n',
        encoding="utf-8",
    )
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
    cursor = source / PLUGINS / "exact_alpha/exact_cursor/exact_dot_cursor-plugin"
    cursor.parent.mkdir()
    (source / PLUGINS / "exact_alpha/exact_dot_cursor-plugin").rename(cursor)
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
