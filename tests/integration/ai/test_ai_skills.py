import json
from pathlib import Path

import pytest
from ai_inventory import AUTHORED_ROOT, authored_inventory

from chezmoi_cli import ChezmoiCli

# The compiler builds one tree for each host.
BUILT = Path(".local/share/dotfiles-ai/built")
MANIFESTS = {
    "antigravity": "plugin.json",
    "claude": ".claude-plugin/plugin.json",
    "codex": ".codex-plugin/plugin.json",
    "cursor": ".cursor-plugin/plugin.json",
}

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
SOURCE_ROOT = REPOSITORY_ROOT / "src/chezmoi"
AUTHORED_SOURCE = SOURCE_ROOT / "dot_local/share/dotfiles-ai/exact_authored/exact_dotfiles"
WRITING_GUIDELINES_SOURCE = AUTHORED_SOURCE / "exact_writing-guidelines"


def _entries(directory: Path) -> list[Path]:
    return [entry for entry in sorted(directory.iterdir()) if entry.name != ".DS_Store"]


def assert_is_skill(entry: Path) -> None:
    """Assert a directory is a skill: it holds a non-empty SKILL.md."""
    skill_md = entry / "SKILL.md"
    assert skill_md.is_file(), f"{entry} is missing SKILL.md"
    assert skill_md.stat().st_size > 0, f"{skill_md} is empty"


def assert_entries_are_valid_skills(skills_dir: Path) -> None:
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
            assert child.is_dir(), (
                f"{child} is not a directory, but {entry} has no SKILL.md so it must be a namespace of skills"
            )
            assert_is_skill(child)


@pytest.fixture(scope="module")
def deployed_authored_paths(chezmoi_dest):
    """Read the authored input that Chezmoi deployed before the compiler ran."""
    return [path.relative_to(chezmoi_dest) for path in (chezmoi_dest / AUTHORED_ROOT).rglob("*")]


@pytest.mark.integration
@pytest.mark.parametrize("plugin_host", MANIFESTS)
def test_built_plugins_are_valid(chezmoi_dest, chezmoi_data, deployed_authored_paths, plugin_host):
    """Every host has a package with its own manifest and the skills of the source, and no direct copies remain."""
    if plugin_host not in chezmoi_data["ai"]["default_hosts"]:
        pytest.skip(f"{plugin_host} is not selected")
    ai = chezmoi_data["ai"]
    inventory = authored_inventory(deployed_authored_paths, ai, plugin_host)
    assert inventory
    owner = ai["marketplaces"]["dotfiles"].get("owner", "dotfiles")
    declarations = ai["authored_plugins"]["dotfiles"]
    for plugin_name, skills in inventory.items():
        plugin_dir = chezmoi_dest / BUILT / plugin_host / "dotfiles/plugins" / plugin_name
        manifest = json.loads((plugin_dir / MANIFESTS[plugin_host]).read_text(encoding="utf-8"))
        assert manifest["name"] == plugin_name
        assert manifest["version"].startswith("1.0.0+")
        assert manifest["author"] == {"name": declarations.get(plugin_name, {}).get("author", owner)}
        built_skills = plugin_dir / "skills"
        names = {path.name for path in _entries(built_skills)} if built_skills.is_dir() else set()
        for skill in skills:
            assert_is_skill(built_skills / skill)
        if names:
            assert manifest["skills"] == (["./skills"] if plugin_host == "antigravity" else "./skills")
            assert_entries_are_valid_skills(built_skills)
        if plugin_host == "codex":
            assert set(manifest["interface"].get("capabilities", [])) == names
            for skill in skills:
                relative = Path("skills") / skill / "agents/openai.yaml"
                source = chezmoi_dest / AUTHORED_ROOT / plugin_name
                override = source / "codex" / relative
                expected = override if override.is_file() else source / relative
                assert (plugin_dir / relative).read_bytes() == expected.read_bytes()
        for name in names if plugin_host != "antigravity" else ():
            assert not (chezmoi_dest / f".{plugin_host}/skills" / name).exists(), f"{name} has a direct copy"


@pytest.mark.integration
@pytest.mark.parametrize(
    ("plugin_host", "index"),
    [("claude", ".claude-plugin/marketplace.json"), ("codex", ".agents/plugins/marketplace.json")],
)
def test_built_marketplace_index_is_valid(chezmoi_dest, chezmoi_data, deployed_authored_paths, plugin_host, index):
    if plugin_host not in chezmoi_data["ai"]["default_hosts"]:
        pytest.skip(f"{plugin_host} is not selected")
    data = json.loads((chezmoi_dest / BUILT / plugin_host / "dotfiles" / index).read_text(encoding="utf-8"))
    assert data["name"] == "dotfiles"
    sources = {plugin["name"]: plugin["source"] for plugin in data["plugins"]}
    for name in authored_inventory(deployed_authored_paths, chezmoi_data["ai"], plugin_host):
        source = sources[name]["path"] if plugin_host == "codex" else sources[name]
        assert source == f"./plugins/{name}"


@pytest.mark.integration
def test_ai_content_state(chezmoi_dest):
    """The state file records the installed items."""
    state = chezmoi_dest / ".local/state/dotfiles"
    records = json.loads((state / "ai-content.json").read_text(encoding="utf-8"))
    assert records["version"] == 2
    assert ".cursor/plugins/local/code-writing" in records["items"]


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
