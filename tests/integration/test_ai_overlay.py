"""Check the "Overlay changes" section of docs/designs/ai-content-lifecycle.md with a synthetic overlay.

The names are examples. Do not add details of a real overlay, because this repository is public.
"""

import json
import re
import shutil

import pytest
from test_ai_content_apply import AUTHORED, ROOT, Machine

SKILL = "---\nname: {}\ndescription: d\n---\n"
AGENT = "---\nname: Helper\ndescription: d\n---\nbody\n"
INIT = """\
[data.ai]
default_hosts = ["claude", "codex", "cursor", "antigravity"]
environment = "desk"

[data.ai.plugins.notes]
installation_method = "chezmoi_external"

[data.ai.plugins.people]
installation_method = "chezmoi_external"

[data.local.bin.agy]
installation_method = "preinstalled"
"""
DATA = """\
[ai.archive_hosts.mirror]
url_format = "file://{root}/mirror/{{repo}}/{{ref}}.tar.gz"

[ai.marketplaces.team]
authored = true
owner = "Example team"
display_name = "Team"

[ai.marketplaces.hosted-one]
source_type = "internal"
source_locator = "example/hosted-one"
hosts = ["claude"]
order = 10

[ai.marketplaces.hosted-one.plugins.alpha]
order = 1

[ai.marketplaces.hosted-two]
source_type = "internal"
source_locator = "example/hosted-two"
hosts = ["claude", "codex"]

[ai.marketplaces.hosted-two.plugins.beta]
environments = ["elsewhere"]

[ai.marketplaces.wrapper]
policy = "ignore"

[ai.authored_plugins.dotfiles.code-writing.skills]
java-writing = "absent"

[ai.authored_plugins.dotfiles.beads-workflows]
enabled = false

[ai.authored_plugins.team.runbooks]
description = "Runbooks."
hosts = ["claude", "codex"]

[ai.authored_plugins.team.elsewhere]
environments = ["elsewhere"]

[ai.authored_plugins.team.notes]
description = "Upstream notes."
"""


class Overlay(Machine):
    """The base source with the files of an overlay that follows the section."""

    def __init__(self, root) -> None:
        super().__init__(root)
        self.write(".chezmoi.toml.tmpl", INIT)
        self.write(".chezmoidata/ai/overlay.toml", DATA.format(root=root))
        team = f"{AUTHORED}/exact_team"
        self.write(f"{team}/exact_runbooks/exact_skills/exact_restart/SKILL.md", SKILL.format("restart"))
        self.write(
            f"{team}/exact_runbooks/dot_claude-plugin/plugin.json.tmpl",
            '{"name": "runbooks", "version": "{{ .ai.environment }}-1", "skills": "./skills"}',
        )
        self.write(f"{team}/exact_elsewhere/exact_skills/exact_other/SKILL.md", SKILL.format("other"))
        names = ("daily", "off", "claude-only")
        archive = self.archive(
            {**{f"content/{name}/SKILL.md": SKILL.format(name) for name in names}, "team/helper.md": AGENT}
        )
        mirrored = root / "mirror/example/archive" / f"{'a' * 40}.tar.gz"
        mirrored.parent.mkdir(parents=True)
        shutil.copy(archive, mirrored)
        # The section tells the overlay to keep pins in its data, and to select the source in its init template.
        source = {"installation_method": "none", "repo": "example/archive", "host": "mirror", "url": ""}
        self.declare(
            archive,
            notes={
                **source,
                "kind": "skills",
                "skills_root": "content",
                "select": {
                    "daily": {"enabled": True, "plugin": "notes"},
                    "off": {"enabled": False, "plugin": "notes"},
                    "claude-only": {"enabled": True, "plugin": "notes", "hosts": ["claude"]},
                },
            },
            people={**source, "kind": "agents", "agents_root": "team", "select": {"helper": {"enabled": True}}},
        )
        for name in ("notes", "people"):
            file = self.source / f".chezmoidata/ai/{name}.toml"
            lines = file.read_text().splitlines(keepends=True)
            file.write_text("".join(line for line in lines if not re.match("installation_method|url ", line)))
        self.run(self.cli.init(prompt_defaults=True))

    def skills(self, host, marketplace, plugin):
        folder = self.home / ROOT / "built" / host / marketplace / "plugins" / plugin / "skills"
        return sorted(path.name for path in folder.iterdir()) if folder.is_dir() else []


@pytest.fixture
def overlay(tmp_path):
    return Overlay(tmp_path)


def test_overlay_that_follows_the_section_applies(overlay):
    overlay.apply()
    claude, codex = overlay.hosts("claude")["plugins"], overlay.hosts("codex")["plugins"]
    base = {"agent-workflows@dotfiles", "code-writing@dotfiles", "writing-guidelines@dotfiles"}
    team = {"notes@team", "runbooks@team"}
    assert set(claude) == {*base, *team, "alpha@hosted-one"}
    assert set(codex) == {*base, *team}
    assert set(overlay.hosts("codex")["marketplaces"]) == {"dotfiles", "team", "hosted-two"}
    assert overlay.skills("claude", "team", "notes") == ["claude-only", "daily"]
    assert overlay.skills("codex", "team", "notes") == ["daily"]
    assert overlay.skills("cursor", "team", "runbooks") == []
    assert "java-writing" not in overlay.skills("claude", "dotfiles", "code-writing")
    manifest = overlay.home / ROOT / "built/claude/team/plugins/runbooks/.claude-plugin/plugin.json"
    assert json.loads(manifest.read_text())["version"] == "desk-1"
    for path in (".claude/agents/people/helper.md", ".codex/agents/people/helper.toml"):
        assert (overlay.home / path).is_file()
    assert overlay.apply().stdout == ""
    overlay.script("verify")


def test_merge_without_the_lock_folder_stops_only_the_overlay_sources(overlay):
    shutil.rmtree(overlay.source / ".ai-lock")
    result = overlay.apply(check=False)
    assert result.returncode != 0
    assert "notes: no lock at" in result.stderr
    assert "people: no lock at" in result.stderr
    assert "code-writing@dotfiles" in overlay.hosts("claude")["plugins"]


@pytest.mark.parametrize(
    ("table", "message"),
    [
        ('[ai.plugins.x]\npath = "p"', "ai.plugins.x.path is not used"),
        ("[ai.plugins.x]\nretired = true", "ai.plugins.x.retired is not used"),
        ('[ai.plugins.x]\ndescription = "d"', "ai.plugins.x (description) is now ai.authored_plugins.<marketplace>.x"),
        ("[ai.plugins.x.host_dirs]", "ai.plugins.x (host_dirs) is now ai.authored_plugins.<marketplace>.x"),
        ('[ai.skills.external.x]\nrepo = "a/b"', 'ai.skills.external is now ai.plugins with kind = "skills"'),
        ('[ai.agents.external.x]\nrepo = "a/b"', 'ai.agents.external is now ai.plugins with kind = "agents"'),
        ('[ai.skills.hosts.x]\nurl_format = "u"', "ai.skills.hosts is now ai.archive_hosts"),
        (
            '[github_archives]\ntar_gz_url_format = "u"',
            "github_archives.tar_gz_url_format is now ai.archive_hosts.github.url_format",
        ),
        ("[ai.plugin_bridge.marketplaces.x]\nauthored = true", "ai.plugin_bridge.marketplaces is now ai.marketplaces"),
        ("[ai.plugin_bridge.plugins.x]", "ai.plugin_bridge.plugins is now ai.marketplaces.<name>.plugins"),
        ("[ai.plugin_bridge.capabilities.x]", "ai.plugin_bridge.capabilities is now ai.marketplaces.<name>.plugins"),
        ("[ai.plugin_bridge]\ndefault_hosts = []", "ai.plugin_bridge.default_hosts is now ai.default_hosts"),
        ('[ai.plugin_bridge]\nenvironment = "e"', "ai.plugin_bridge.environment is now ai.environment"),
        ("[ai.plugin_bridge.marketplace]", "ai.plugin_bridge.marketplace is now ai.marketplaces.<name>"),
        ("[ai.plugin_manifest_paths]", "ai.plugin_manifest_paths is not used"),
    ],
)
def test_old_key_stops_apply_and_names_the_new_key(overlay, table, message):
    overlay.write(".chezmoidata/stale.toml", f"{table}\n")
    result = overlay.apply(check=False)
    assert result.returncode != 0
    assert message in result.stderr
    assert not (overlay.home / "claude.json").exists()


@pytest.mark.parametrize(
    "path",
    [
        "exact_plugins/exact_x/exact_skills/exact_a/SKILL.md",
        "exact_plugins/exact_x/dot_mcp.json",
        "dot_claude-plugin/marketplace.json.tmpl",
    ],
)
def test_plugins_in_the_old_source_folder_stop_apply(overlay, path):
    overlay.write(f"dot_local/share/agent-plugins/marketplace/{path}", "x")
    result = overlay.apply(check=False)
    assert result.returncode != 0
    assert "move dot_local/share/agent-plugins" in result.stderr
    assert not (overlay.home / "claude.json").exists()


def test_bytecode_in_the_old_source_folder_is_not_a_plugin(overlay):
    folder = "dot_local/share/agent-plugins/marketplace/exact_plugins/exact_x/exact_skills/exact_a"
    overlay.write(f"{folder}/__pycache__/a.pyc", "x")
    overlay.apply()
