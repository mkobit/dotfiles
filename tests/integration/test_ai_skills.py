import asyncio
import json
import shutil
import tomllib
from pathlib import Path

import pytest
from chezmoi_test_data import installation_method

from chezmoi_cli import ChezmoiCli

# Antigravity remains a direct skill consumer.
DIRECT_SKILL_DIRS = [
    pytest.param(Path(".gemini/antigravity-cli/skills"), frozenset(), id="antigravity"),
]

# Claude, Codex, and Cursor share each authored plugin folder; each reads its own manifest.
PLUGINS_ROOT = Path(".local/share/agent-plugins/marketplace/plugins")
AUTHORED_PLUGINS = ("mkobit-dotfiles", "code-writing", "agent-workflows", "writing-guidelines")
CODE_WRITING_SKILLS = {"black-box-testing", "java-writing", "mise-writing", "test-invariants"}
WRITING_GUIDELINES_SKILLS = {"technical-writing"}
PLUGIN_HOSTS = ["claude", "codex", "cursor"]

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
SOURCE_ROOT = REPOSITORY_ROOT / "src/chezmoi"
BUNDLE_SOURCE = SOURCE_ROOT / "dot_local/share/agent-plugins/marketplace/exact_plugins/exact_mkobit-dotfiles"
WRITING_GUIDELINES_SOURCE = (
    SOURCE_ROOT / "dot_local/share/agent-plugins/marketplace/exact_plugins/exact_writing-guidelines"
)


def _entries(directory: Path) -> list[Path]:
    return [entry for entry in sorted(directory.iterdir()) if entry.name != ".DS_Store"]


def assert_is_skill(entry: Path) -> None:
    """Assert a directory is a skill: it holds a non-empty SKILL.md."""
    skill_md = entry / "SKILL.md"
    assert skill_md.is_file(), f"{entry} is missing SKILL.md"
    assert skill_md.stat().st_size > 0, f"{skill_md} is empty"


def assert_entries_are_valid_skills(skills_dir: Path, allowed_marker_files: frozenset[Path] = frozenset()) -> None:
    """Assert every entry is a skill, or a namespace whose children are skills.

    Claude Code discovers one level of nesting, so slack/format-message/SKILL.md is
    a real skill rather than a broken deployment — plugin-provided and
    overlay-authored skills both arrive this way. An entry with no SKILL.md of its
    own is therefore treated as a namespace and its children are checked instead,
    which is why a flat-only assertion reported healthy deployments as failures.
    """
    for entry in _entries(skills_dir):
        assert entry.is_dir(), f"{entry} is not a directory; deployed skills must be directories"
        if (entry / "SKILL.md").is_file():
            assert_is_skill(entry)
            continue

        nested = _entries(entry)
        assert nested, f"{entry} has neither a SKILL.md nor any nested skills"
        for child in nested:
            relative_child = child.relative_to(skills_dir)
            if relative_child in allowed_marker_files:
                assert child.is_file(), f"allowed marker {child} is not a file"
                continue
            assert child.is_dir(), (
                f"{child} is not a directory, but {entry} has no SKILL.md so it must be a namespace of skills"
            )
            assert_is_skill(child)


async def _render(relative: str, config: Path) -> str:
    """Render one source template with the specified configuration."""
    result = await (
        ChezmoiCli(config=config, config_format="toml", source=REPOSITORY_ROOT)
        .execute_template(file=SOURCE_ROOT / relative)
        .run_async()
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


@pytest.mark.integration
@pytest.mark.parametrize(("relative_dir", "allowed_marker_files"), DIRECT_SKILL_DIRS)
def test_direct_skill_dir_deployed_and_valid(chezmoi_data, chezmoi_dest, relative_dir, allowed_marker_files):
    """Verify each direct skill consumer receives a non-empty valid skill tree."""
    if installation_method(chezmoi_data, "local.bin.agy") in {"none", "uninstall"}:
        pytest.skip("Antigravity CLI is disabled")

    skills_dir = chezmoi_dest / relative_dir
    assert skills_dir.is_dir(), f"{skills_dir} does not exist after chezmoi apply"
    assert any(skills_dir.iterdir()), f"{skills_dir} contains no skills"
    assert_entries_are_valid_skills(skills_dir, allowed_marker_files)


@pytest.mark.integration
@pytest.mark.parametrize("plugin_name", AUTHORED_PLUGINS)
@pytest.mark.parametrize("plugin_host", PLUGIN_HOSTS)
def test_plugin_host_manifest_deployed_and_valid(chezmoi_dest, plugin_name, plugin_host):
    """Every host reads its own manifest in each plugin folder, and no direct copies remain."""
    plugin_dir = chezmoi_dest / PLUGINS_ROOT / plugin_name
    manifest = json.loads((plugin_dir / f".{plugin_host}-plugin/plugin.json").read_text(encoding="utf-8"))
    assert manifest["name"] == plugin_name
    assert manifest["version"].startswith("1.0.0+")
    assert manifest["author"] == {"name": "mkobit"}
    skills = manifest["skills"] if isinstance(manifest["skills"], list) else [manifest["skills"]]
    assert "./skills" in skills
    for path in skills:
        assert_entries_are_valid_skills(plugin_dir / path)
    deployed_skill_names = {path.name for path in _entries(plugin_dir / "skills")}
    if plugin_name == "code-writing":
        assert deployed_skill_names == CODE_WRITING_SKILLS
    if plugin_name == "writing-guidelines":
        assert deployed_skill_names == WRITING_GUIDELINES_SKILLS
    if plugin_name == "mkobit-dotfiles":
        assert "technical-writing" not in deployed_skill_names
    if plugin_host == "codex":
        assert set(manifest["interface"]["capabilities"]) >= deployed_skill_names
    direct_skills_dir = chezmoi_dest / f".{plugin_host}" / "skills"
    for plugin_skill in _entries(plugin_dir / "skills"):
        assert not (direct_skills_dir / plugin_skill.name).exists(), (
            f"{plugin_skill.name} remains in {direct_skills_dir}"
        )


@pytest.mark.integration
@pytest.mark.parametrize(
    ("plugin_name", "skill_name", "display_name"),
    [
        ("mkobit-dotfiles", "beads", "Beads"),
        ("code-writing", "java-writing", "Java writing"),
        ("code-writing", "test-invariants", "Test invariants"),
        ("code-writing", "black-box-testing", "Black-box testing"),
        ("writing-guidelines", "technical-writing", "Technical writing"),
    ],
)
def test_codex_base_skill_display_name_and_id(chezmoi_dest, plugin_name, skill_name, display_name):
    """The deployed skill retains its ID and includes the Codex display name."""
    skill = chezmoi_dest / PLUGINS_ROOT / plugin_name / "skills" / skill_name
    assert f'display_name: "{display_name}"' in (skill / "agents/openai.yaml").read_text()
    assert f"name: {skill_name}" in (skill / "SKILL.md").read_text()


@pytest.mark.integration
@pytest.mark.parametrize("plugin_name", AUTHORED_PLUGINS)
def test_antigravity_plugin_manifest_deployed_and_valid(chezmoi_dest, plugin_name):
    """Antigravity reads the plugin root manifest and its skills."""
    plugin_dir = chezmoi_dest / PLUGINS_ROOT / plugin_name
    manifest = json.loads((plugin_dir / "plugin.json").read_text(encoding="utf-8"))
    assert manifest["name"] == plugin_name
    assert manifest["skills"] == ["./skills"]
    assert manifest["version"].startswith("1.0.0+")
    if plugin_name == "code-writing":
        assert {path.name for path in _entries(plugin_dir / "skills")} == CODE_WRITING_SKILLS
    if plugin_name == "writing-guidelines":
        assert {path.name for path in _entries(plugin_dir / "skills")} == WRITING_GUIDELINES_SKILLS


@pytest.mark.integration
def test_marketplace_manifests_deployed_and_valid(chezmoi_dest):
    """Verify marketplace manifests and bridge provenance are deployed and valid."""
    marketplace = chezmoi_dest / ".local/share/agent-plugins/marketplace"
    codex = json.loads((marketplace / ".agents/plugins/marketplace.json").read_text(encoding="utf-8"))
    assert codex["name"] == "dotfiles"
    codex_plugins = {plugin["name"]: plugin for plugin in codex["plugins"]}
    for plugin_name in AUTHORED_PLUGINS:
        assert codex_plugins[plugin_name]["source"]["path"] == f"./plugins/{plugin_name}"
    for host_path in (".claude-plugin/marketplace.json", ".cursor-plugin/marketplace.json"):
        data = json.loads((marketplace / host_path).read_text(encoding="utf-8"))
        assert data["name"] == "dotfiles"
        plugins = {plugin["name"]: plugin["source"] for plugin in data["plugins"]}
        for plugin_name in AUTHORED_PLUGINS:
            assert plugins[plugin_name] == f"./plugins/{plugin_name}"

    json.loads((marketplace / "bridge-provenance.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    "disable_code_writing",
    [pytest.param(False, id="default"), pytest.param(True, id="code-writing-disabled")],
)
async def test_host_skill_roots_remove_old_managed_paths(tmp_path, disable_code_writing):
    """Each host lists old managed paths for removal."""
    config = Path("/dev/null")
    if disable_code_writing:
        config = tmp_path / "chezmoi.toml"
        config.write_text("[data.ai.plugin_bridge.capabilities.code-writing]\nenabled = false\n")

    templates = {host: f"dot_{host}/.chezmoiremove.tmpl" for host in ("claude", "codex", "cursor")}
    async with asyncio.TaskGroup() as group:
        renders = {host: group.create_task(_render(relative, config)) for host, relative in templates.items()}
    rendered = {host: set(task.result().splitlines()) for host, task in renders.items()}
    for host, lines in rendered.items():
        for name in (
            "docker-sandboxes",
            "example_skill",
            "modern-java-patterns",
            "technical-writing",
            "write-agent-context",
        ):
            assert f"skills/{name}" in lines, (templates[host], name)
        for name in (
            "beads",
            "black-box-testing",
            "java-writing",
            "pr-reviewer",
            "test-invariants",
            "typescript-expert",
        ):
            assert f"skills/{name}" not in lines, (templates[host], name)
        if disable_code_writing:
            assert "skills/code-writing" not in lines, templates[host]
    for host in ("claude", "codex"):
        assert "plugins/cache/dotfiles/mkobit-dotfiles/*/skills/modern-java-patterns" in rendered[host]
        assert "plugins/cache/dotfiles/mkobit-dotfiles/*/skills/technical-writing" in rendered[host]
    assert "plugins/local/mkobit-dotfiles" not in rendered["cursor"]


@pytest.mark.integration
def test_retired_modern_java_patterns_removed(chezmoi_dest):
    """Retired modern-java-patterns paths are absent after apply."""
    assert not (chezmoi_dest / PLUGINS_ROOT / "mkobit-dotfiles/skills/modern-java-patterns").exists()
    assert not (chezmoi_dest / ".gemini/antigravity-cli/skills/modern-java-patterns").exists()


GLOBAL_MODERN_WEB_PATHS = (
    ".cursor/plugins/local/modern-web-guidance",
    ".codex/skills/.source-modern-web-guidance",
    *(
        f"{agent}/plugins/cache/dotfiles/mkobit-dotfiles/{version}/skills/{skill}"
        for agent in (".claude", ".codex")
        for version in ("old", "older")
        for skill in ("modern-web-guidance", "chrome-extensions")
    ),
    *(
        f"{agent}/skills/{skill}"
        for agent in (".claude", ".codex", ".cursor", ".gemini/antigravity-cli")
        for skill in ("modern-web-guidance", "chrome-extensions")
    ),
)


@pytest.mark.integration
def test_global_modern_web_guidance_removed(chezmoi_dest):
    """Global guidance copies are absent after apply."""
    for relative in GLOBAL_MODERN_WEB_PATHS:
        assert not (chezmoi_dest / relative).exists(), relative
    for agent in (".claude", ".codex"):
        cache = chezmoi_dest / agent / "plugins/cache/dotfiles/mkobit-dotfiles"
        for skill in ("modern-web-guidance", "chrome-extensions"):
            assert not list(cache.glob(f"*/skills/{skill}")), (agent, skill)


@pytest.mark.integration
def test_plugin_bridge_ownership_state(chezmoi_dest):
    """Verify agent-plugin ownership records have five tab-separated fields with a provenance."""
    state_file = chezmoi_dest / ".local/state/dotfiles/agent-plugin-ownership"
    if not state_file.is_file():
        return
    for line in state_file.read_text(encoding="utf-8").splitlines():
        if not line:
            continue
        fields = line.split("\t")
        assert len(fields) == 5, f"expected 5 tab-separated fields in {line!r}, got {len(fields)}"
        assert fields[4] in {"owned", "ambiguous"}, line


# Tool agent directories actively deployed to by .chezmoiexternals/ai-agents.toml.tmpl.
ACTIVE_AGENT_DIRS = [
    pytest.param(Path(".claude/agents"), id="claude"),
]


@pytest.mark.integration
@pytest.mark.parametrize("relative_dir", ACTIVE_AGENT_DIRS)
def test_agents_dir_deployed_and_valid(chezmoi_dest, relative_dir):
    """Verify each deployed agent source directory contains only non-empty .md agent files."""
    agents_dir = chezmoi_dest / relative_dir
    assert agents_dir.is_dir(), f"{agents_dir} does not exist after chezmoi apply"
    source_dirs = [entry for entry in sorted(agents_dir.iterdir()) if entry.name != ".DS_Store"]
    assert source_dirs, f"{agents_dir} contains no agent sources"
    for source_dir in source_dirs:
        assert source_dir.is_dir(), f"{source_dir} is not a directory; agent sources must be directories"
        agent_files = [entry for entry in sorted(source_dir.iterdir()) if entry.name != ".DS_Store"]
        assert agent_files, f"{source_dir} contains no agents"
        for agent_file in agent_files:
            assert agent_file.suffix == ".md", f"{agent_file} is not an .md agent file"
            assert agent_file.stat().st_size > 0, f"{agent_file} is empty"


@pytest.mark.integration
def test_codex_agent_roles_deployed_and_loadable(chezmoi_dest):
    """Codex agents are TOML roles, not markdown, and every required key must be present.

    Codex silently skips a role file it cannot parse — it only says so as a startup
    warning — so a malformed one would otherwise look like a working deployment
    with a missing agent. See test_codex_reports_no_agent_role_warnings.
    """
    agents_dir = chezmoi_dest / ".codex/agents"
    assert agents_dir.is_dir(), f"{agents_dir} does not exist after chezmoi apply"

    role_files = sorted(agents_dir.rglob("*.toml"))
    assert role_files, f"{agents_dir} contains no .toml agent roles"

    for role_file in role_files:
        assert role_file.stat().st_size > 0, f"{role_file} is empty"
        parsed = tomllib.loads(role_file.read_text())
        for key in ("name", "description", "developer_instructions"):
            assert parsed.get(key), f"{role_file} is missing required key {key!r}"

    stray = [entry for entry in agents_dir.rglob("*") if entry.is_file() and entry.suffix != ".toml"]
    assert not stray, f"non-TOML files under {agents_dir}: {stray}"


@pytest.mark.integration
def test_codex_reports_no_agent_role_warnings(host):
    """Ask Codex itself whether it loaded the roles, rather than trusting the file layout.

    `codex doctor` emits "Ignoring malformed agent role definition" per bad file and
    counts it under startup warnings. Verified to fire for a role missing
    developer_instructions, including one nested in a subdirectory, so silence here
    is meaningful rather than vacuous.
    """
    if not shutil.which("codex"):
        pytest.skip("codex is not installed")

    result = host.run("codex doctor")
    offenders = [
        line.strip() for line in f"{result.stdout}\n{result.stderr}".splitlines() if "malformed agent role" in line
    ]
    assert not offenders, "codex rejected deployed agent roles:\n" + "\n".join(offenders)


def test_technical_writing_template_accepts_missing_ai_root(tmp_path):
    """The optional content path is safe when the entire ai data root is absent."""
    skill_root = WRITING_GUIDELINES_SOURCE / "exact_skills/exact_technical-writing"
    skill_file = next(path for path in skill_root.iterdir() if path.name.startswith("SKILL.md"))
    config = tmp_path / "chezmoi.toml"
    config.write_text("")
    source = tmp_path / "source"
    source.mkdir()
    result = ChezmoiCli(source=source, config=config).execute_template().run(input=skill_file.read_text())
    assert result.returncode == 0, result.stderr
    assert result.stdout.startswith("---\nname: technical-writing\ndescription: ")
    assert "{{" not in result.stdout
    assert "}}" not in result.stdout
    assert "# Technical writing\n" in result.stdout
    for reference in ("references/asd-ste100.md", "references/google-tech-writing.md", "references/sources.md"):
        assert reference in result.stdout
        assert (skill_root / "exact_references" / Path(reference).name).is_file()


def test_technical_writing_template_applies_content_overrides(tmp_path):
    """Overlay content overrides replace the default description and append instructions."""
    skill_root = WRITING_GUIDELINES_SOURCE / "exact_skills/exact_technical-writing"
    skill_file = next(path for path in skill_root.iterdir() if path.name.startswith("SKILL.md"))
    config = tmp_path / "chezmoi.toml"
    config.write_text("")
    source = tmp_path / "source"
    source.mkdir()
    override = {
        "ai": {
            "skills": {
                "content": {
                    "technical-writing": {
                        "description": "Custom writing rules.",
                        "instructions": "## Local rules\nFollow internal style.",
                    }
                }
            }
        }
    }
    result = (
        ChezmoiCli(source=source, config=config)
        .execute_template(override_data=override)
        .run(input=skill_file.read_text())
    )
    assert result.returncode == 0, result.stderr
    assert 'description: "Custom writing rules."' in result.stdout
    assert result.stdout.endswith("\n## Local rules\nFollow internal style.\n")
