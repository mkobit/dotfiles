"""Tests for the public contract: authored folders and a catalog in, host trees and a report out."""

import json
import os
import re

import pytest
from workspace import CLAUDE, CODEX, HOSTS, marketplace
from workspace import Workspace as Base

MANIFESTS = {
    "antigravity": "plugin.json",
    "claude": ".claude-plugin/plugin.json",
    "codex": ".codex-plugin/plugin.json",
    "cursor": ".cursor-plugin/plugin.json",
}


@pytest.fixture
def workspace(tmp_path, capsys):
    workspace = Base(tmp_path, capsys)
    workspace.catalog["marketplaces"]["market"] = {
        "installation_method": "authored",
        "owner": "someone",
        "display_name": "The market",
    }
    return workspace


def test_one_source_gives_one_tree_for_each_host(workspace):
    workspace.write({"tool/skills/a/SKILL.md": "a", "tool/scripts/run.sh": "#!/bin/sh\n"})
    (workspace.authored / "market/tool/scripts/run.sh").chmod(0o755)
    workspace.declare("tool", description="Does work.", author="writer")
    assert workspace.build() == {f"{host}/market": {"tool": "plugins/tool"} for host in HOSTS}
    index = {"antigravity": [], "claude": [CLAUDE], "codex": [CODEX], "cursor": []}
    for host, manifest in MANIFESTS.items():
        expected = [
            *index[host],
            *(f"plugins/tool/{path}" for path in (manifest, "scripts/run.sh", "skills/a/SKILL.md")),
        ]
        assert workspace.files(f"{host}/market") == sorted(expected)
        assert (workspace.output / host / "market/plugins/tool/scripts/run.sh").stat().st_mode & 0o777 == 0o755

    manifests = {host: workspace.json(f"{host}/market/plugins/tool/{path}") for host, path in MANIFESTS.items()}
    versions = [manifest.pop("version") for manifest in manifests.values()]
    assert all(re.fullmatch(r"1\.0\.0\+[0-9a-f]{12}", version) for version in versions)
    base = {"name": "tool", "description": "Does work.", "author": {"name": "writer"}}
    assert manifests == {
        "antigravity": {**base, "skills": ["./skills"]},
        "claude": {**base, "skills": "./skills"},
        "cursor": {**base, "skills": "./skills"},
        "codex": {
            **base,
            "skills": "./skills",
            "interface": {
                "displayName": "tool",
                "shortDescription": "Does work.",
                "developerName": "writer",
                "category": "Productivity",
                "capabilities": ["a"],
            },
        },
    }
    assert workspace.json(f"claude/market/{CLAUDE}") == {
        "name": "market",
        "owner": {"name": "someone"},
        "plugins": [{"name": "tool", "source": "./plugins/tool"}],
    }
    assert workspace.json(f"codex/market/{CODEX}") == {
        "name": "market",
        "interface": {"displayName": "The market"},
        "plugins": [
            {
                "name": "tool",
                "source": {"source": "local", "path": "./plugins/tool"},
                "policy": {"installation": "AVAILABLE", "authentication": "ON_INSTALL"},
                "category": "Productivity",
            }
        ],
    }


def test_folder_without_declaration_or_skills_gets_a_plain_manifest(workspace):
    workspace.write({"tool/.gitkeep": ""})
    workspace.build()
    manifest = workspace.json("codex/market/plugins/tool/.codex-plugin/plugin.json")
    del manifest["version"]
    assert manifest == {
        "name": "tool",
        "description": "",
        "author": {"name": "someone"},
        "interface": {
            "displayName": "tool",
            "shortDescription": "",
            "developerName": "someone",
            "category": "Productivity",
        },
    }


def test_host_skills_go_only_to_their_host(workspace):
    workspace.write(
        {"tool/skills/a/SKILL.md": "a", "tool/claude/skills/b/SKILL.md": "b", "tool/codex/skills/c/SKILL.md": "c"}
    )
    workspace.build()
    skills = {
        host: [path for path in workspace.files(f"{host}/market/plugins/tool") if "SKILL" in path] for host in HOSTS
    }
    assert skills == {
        "antigravity": ["skills/a/SKILL.md"],
        "claude": ["skills/a/SKILL.md", "skills/b/SKILL.md"],
        "codex": ["skills/a/SKILL.md", "skills/c/SKILL.md"],
        "cursor": ["skills/a/SKILL.md"],
    }
    codex = workspace.json("codex/market/plugins/tool/.codex-plugin/plugin.json")
    assert codex["interface"]["capabilities"] == ["a", "c"]


def test_host_folder_goes_to_the_top_of_its_host_package(workspace):
    workspace.write({"tool/claude/.mcp.json": "{}", "tool/codex/.mcp.json": "[]", "tool/notes.md": "n"})
    workspace.build()
    files = {host: workspace.files(f"{host}/market/plugins/tool") for host in HOSTS}
    assert ".mcp.json" in files["claude"]
    assert ".mcp.json" in files["codex"]
    assert all(".mcp.json" not in files[host] for host in ("antigravity", "cursor"))
    assert all(not any(path.startswith(("claude/", "codex/")) for path in paths) for paths in files.values())
    assert (workspace.output / "codex/market/plugins/tool/.mcp.json").read_text() == "[]"


def test_host_file_with_the_path_of_a_shared_file_is_rejected(workspace):
    workspace.write({"tool/.mcp.json": "{}", "tool/claude/.mcp.json": "{}"})
    assert "duplicate path '.mcp.json'" in workspace.error()


def test_plugin_text_goes_to_the_codex_interface(workspace):
    workspace.write({"tool/skills/a/SKILL.md": "a"})
    workspace.declare(
        "tool",
        description="Short.",
        codex={"display_name": "Tool", "long_description": "Long.", "default_prompt": ["Do it."]},
    )
    workspace.build()
    interface = workspace.json("codex/market/plugins/tool/.codex-plugin/plugin.json")["interface"]
    assert interface == {
        "displayName": "Tool",
        "shortDescription": "Short.",
        "longDescription": "Long.",
        "developerName": "someone",
        "category": "Productivity",
        "capabilities": ["a"],
        "defaultPrompt": ["Do it."],
    }
    claude = workspace.json("claude/market/plugins/tool/.claude-plugin/plugin.json")
    assert set(claude) == {"name", "description", "author", "skills", "version"}


def test_codex_text_that_is_not_set_is_left_out(workspace):
    workspace.write({"tool/a": ""})
    workspace.declare("tool", description="Short.", codex={"long_description": "Long."})
    workspace.build()
    interface = workspace.json("codex/market/plugins/tool/.codex-plugin/plugin.json")["interface"]
    assert interface["displayName"] == "tool"
    assert interface["longDescription"] == "Long."
    assert "defaultPrompt" not in interface


def test_host_skill_with_the_name_of_a_shared_skill_is_rejected(workspace):
    workspace.write({"tool/skills/a/SKILL.md": "a", "tool/claude/skills/a/SKILL.md": "b"})
    assert "duplicate path 'skills/a" in workspace.error()


@pytest.mark.parametrize("link", ["claude", "claude/skills"])
def test_linked_host_skills_folder_is_rejected(workspace, link):
    workspace.write({"tool/real/skills/b/SKILL.md": ""})
    path = workspace.authored / "market/tool" / link
    path.parent.mkdir(parents=True, exist_ok=True)
    path.symlink_to(workspace.authored / "market/tool/real")
    assert f"{link} must be a folder" in workspace.error()


def test_native_manifest_is_unchanged_and_stays_with_its_host(workspace):
    native = {path: f'{{"name": "tool", "native": "{host}", "skills": "./skills"}}' for host, path in MANIFESTS.items()}
    workspace.write({**{f"tool/{path}": content for path, content in native.items()}, "tool/skills/a/SKILL.md": ""})
    workspace.build()
    index = {"antigravity": [], "claude": [CLAUDE], "codex": [CODEX], "cursor": []}
    for host, path in MANIFESTS.items():
        expected = [*index[host], f"plugins/tool/{path}", "plugins/tool/skills/a/SKILL.md"]
        assert workspace.files(f"{host}/market") == sorted(expected)
        assert (workspace.output / host / "market/plugins/tool" / path).read_text() == native[path]


@pytest.mark.parametrize(
    ("manifest", "message"),
    [
        ("{", "is not valid JSON"),
        ("[]", "must contain an object"),
        ('{"name": "other"}', "name must be 'tool'"),
        ('{"name": "tool", "skills": "./missing"}', "skills must name folders"),
        ('{"name": "tool", "skills": ["./skills", "./file"]}', "skills must name folders"),
        ('{"name": "tool", "skills": "/skills"}', "skills must name folders"),
        ('{"name": "tool", "skills": 1}', "skills must name folders"),
    ],
)
def test_invalid_native_manifest_is_rejected(workspace, manifest, message):
    workspace.write({"tool/.claude-plugin/plugin.json": manifest, "tool/skills/a/SKILL.md": "", "tool/file": ""})
    assert message in workspace.error()


def test_deselected_content_is_left_out(workspace):
    workspace.write(
        {
            "tool/skills/keep/SKILL.md": "",
            "tool/skills/gone/SKILL.md": "",
            "tool/skills/codex-only/SKILL.md": "",
            "tool/claude/skills/host-gone/SKILL.md": "",
            "off/skills/a/SKILL.md": "",
        }
    )
    workspace.catalog["marketplaces"]["market"]["hosts"] = ["claude", "codex"]
    skills = {"gone": {"hosts": []}, "host-gone": {"hosts": []}, "codex-only": {"hosts": ["codex"]}, "keep": {}}
    workspace.declare("tool", hosts=["claude", "cursor"], skills=skills)
    workspace.declare("off", hosts=[])
    assert workspace.build() == {"claude/market": {"tool": "plugins/tool"}}
    assert workspace.files("claude/market/plugins/tool") == [".claude-plugin/plugin.json", "skills/keep/SKILL.md"]
    assert sorted(path.name for path in workspace.output.iterdir()) == ["claude"]


def test_version_and_bytes_depend_only_on_the_package_content(workspace, tmp_path):
    workspace.write({"tool/skills/a/SKILL.md": "a", ".DS_Store": "one"})
    workspace.catalog["default_hosts"] = ["claude"]

    def result(name):
        workspace.build(tmp_path / name)
        root = tmp_path / name / "claude/market"
        files = {path.relative_to(root).as_posix(): path.read_bytes() for path in root.rglob("*") if path.is_file()}
        return json.loads(files["plugins/tool/.claude-plugin/plugin.json"])["version"], files

    first = result("first")
    workspace.write({".DS_Store": "two", "tool/x.pyc": ""})
    os.utime(workspace.authored / "market/tool/skills/a/SKILL.md", (1, 1))
    assert result("same") == first
    workspace.write({"tool/skills/a/SKILL.md": "b"})
    content = result("content")[0]
    workspace.declare("tool", description="new")
    identity = result("identity")[0]
    assert len({first[0], content, identity}) == 3


@pytest.mark.parametrize(
    ("keys", "message"),
    [
        ({"owner": 1}, "owner must be a string"),
        ({"hosts": ["emacs"]}, "hosts"),
        ({"installation_method": "none"}, "must be authored, host_download, or preinstalled, got 'none'"),
        ({"installation_method": None}, "must be authored, host_download, or preinstalled"),
    ],
)
def test_invalid_marketplace_is_rejected(workspace, keys, message):
    workspace.write({"tool/a": ""})
    workspace.catalog["marketplaces"]["market"].update(keys)
    assert message in workspace.error()


@pytest.mark.parametrize(
    ("keys", "message"),
    [
        ({"descripton": "x"}, "unknown keys descripton"),
        ({"description": 1}, "description must be a string"),
        ({"author": None}, "author must be a string"),
        ({"enabled": False}, "ai.authored_plugins.market.tool: unknown keys enabled"),
        ({"hosts": ["emacs"]}, "hosts"),
        ({"hosts": "claude"}, "hosts"),
        ({"environments": ["work"]}, "ai.authored_plugins.market.tool: unknown keys environments"),
        ({"skills": {"typo": {}}}, "no skill folder for the declared skills typo"),
        ({"skills": {"a": "absent"}}, "skills.a must be a table"),
        ({"skills": ["a"]}, "skills must be a table"),
        ({"display_name": "Tool"}, "ai.authored_plugins.market.tool: unknown keys display_name"),
        ({"codex": "Tool"}, "codex must be a table"),
        ({"codex": {"displayname": "Tool"}}, "codex: unknown keys displayname"),
        ({"codex": {"display_name": 1}}, "codex.display_name must be a string"),
        ({"codex": {"long_description": ""}}, "codex.long_description must not be empty"),
        ({"codex": {"default_prompt": "Do it."}}, "codex.default_prompt must be a list"),
        ({"codex": {"default_prompt": []}}, "codex.default_prompt must be a list of strings that are not empty"),
        ({"codex": {"default_prompt": [""]}}, "codex.default_prompt must be a list of strings that are not empty"),
    ],
)
def test_invalid_plugin_declaration_is_rejected(workspace, keys, message):
    workspace.write({"tool/a": ""})
    workspace.declare("tool", **keys)
    assert message in workspace.error()
    assert not (workspace.output / "claude").exists()


@pytest.mark.parametrize(
    ("files", "message"),
    [
        ({"Tool/a": ""}, "invalid name 'Tool'"),
        ({"tool/skills/Bad_Name/SKILL.md": ""}, "invalid name 'Bad_Name'"),
        ({"stray": "", "tool/a": ""}, "can contain only folders, found stray"),
        ({"tool/Skills/a/SKILL.md": ""}, "'Skills' must be 'skills'"),
        ({"tool/Claude/a": ""}, "'Claude' must be 'claude'"),
        ({"tool/.Codex-Plugin/plugin.json": ""}, "'.Codex-Plugin' must be '.codex-plugin'"),
    ],
)
def test_invalid_source_is_rejected(workspace, files, message, tmp_path):
    (tmp_path / "case").touch()
    if len({path.lower() for path in files}) < len(files) and (tmp_path / "CASE").exists():
        pytest.skip("this file system ignores case")
    workspace.write(files)
    assert message in workspace.error()


@pytest.mark.parametrize(
    ("target", "message"),
    [
        ("/etc/passwd", "absolute link target"),
        ("../other/a", "leaves the package"),
    ],
)
def test_link_that_leaves_the_plugin_is_rejected(workspace, target, message):
    workspace.write({"tool/a": "", "other/a": ""})
    (workspace.authored / "market/tool/link").symlink_to(target)
    assert message in workspace.error()


@pytest.mark.parametrize("target", ["../missing", "../codex/only", "../skills/gone"])
def test_link_without_a_target_in_the_package_is_rejected(workspace, target):
    workspace.write({"tool/codex/only": "", "tool/skills/gone/SKILL.md": "", "tool/d/a": ""})
    (workspace.authored / "market/tool/d/link").symlink_to(target)
    workspace.declare("tool", hosts=["claude"], skills={"gone": {"hosts": []}})
    assert "has no target in the claude package" in workspace.error()


def test_linked_skill_folder_is_a_skill(workspace):
    workspace.write({"tool/shared/a/SKILL.md": "a", "tool/skills/.gitkeep": ""})
    (workspace.authored / "market/tool/skills/a").symlink_to("../shared/a")
    workspace.build()
    package = workspace.output / "codex/market/plugins/tool"
    assert os.readlink(package / "skills/a") == "../shared/a"
    assert workspace.json("codex/market/plugins/tool/.codex-plugin/plugin.json")["interface"]["capabilities"] == ["a"]


def test_linked_plugin_folder_is_rejected(workspace):
    workspace.write({"tool/a": ""})
    (workspace.authored / "market/other").symlink_to("tool")
    assert "can contain only folders, found other" in workspace.error()


def test_link_that_leaves_the_package_after_a_move_is_rejected(workspace):
    workspace.write({"tool/shared": "", "tool/claude/skills/a/SKILL.md": ""})
    (workspace.authored / "market/tool/claude/skills/a/shared").symlink_to("../../../shared")
    assert "leaves the package" in workspace.error()


def test_linked_skills_folder_is_rejected(workspace):
    workspace.write({"tool/shared/a/SKILL.md": ""})
    (workspace.authored / "market/tool/skills").symlink_to("shared")
    assert "skills must be a folder" in workspace.error()


def test_missing_folders_are_errors(workspace):
    workspace.declare("ghost", hosts=[])
    assert "no folder" in workspace.error()
    workspace.write({"tool/a": ""})
    assert "no folder for the declared plugins ghost" in workspace.error()


def test_files_of_python_and_macos_are_left_out(workspace):
    ignored = [
        ".DS_Store",
        "tool/skills/.DS_Store",
        "tool/skills/a/scripts/__pycache__/x",
        "tool/skills/a/scripts/x.pyc",
    ]
    workspace.write(dict.fromkeys([*ignored, "tool/skills/a/scripts/x.py"], "x"))
    workspace.catalog["default_hosts"] = ["claude"]
    workspace.build()
    assert workspace.files("claude/market/plugins/tool") == [".claude-plugin/plugin.json", "skills/a/scripts/x.py"]


@pytest.mark.parametrize("name", ["undeclared", "typo"])
def test_content_without_an_authored_marketplace_is_an_error(workspace, name):
    workspace.write({"tool/a": ""})
    if name == "typo":
        workspace.declare("tool", marketplace="typo")
    else:
        workspace.write({"lost/a": ""}, marketplace="undeclared")
    error = workspace.error()
    assert name in error
    assert "has no authored marketplace" in error


def test_ignored_marketplace_is_not_built(workspace):
    workspace.catalog["marketplaces"]["market"]["installation_method"] = "preinstalled"
    workspace.write({"tool/a": ""})
    workspace.declare("tool")
    workspace.add("source", {CLAUDE: marketplace("market")})
    assert workspace.build() == {}


def test_missing_authored_directory_fails_the_build(workspace):
    workspace.authored.rmdir()
    assert "no folder" in workspace.error()


@pytest.mark.skipif(os.geteuid() == 0, reason="root can read each file")
def test_unreadable_file_fails_the_build(workspace):
    workspace.write({"tool/a": ""})
    (workspace.authored / "market/tool/a").chmod(0o000)
    assert "Permission denied" in workspace.error()


def test_plugin_name_in_two_marketplaces_is_an_error(workspace):
    workspace.catalog["marketplaces"]["second"] = {"installation_method": "authored"}
    workspace.write({"tool/a": ""})
    workspace.write({"tool/a": ""}, marketplace="second")
    message = "antigravity plugin tool has more than one source: ai.marketplaces.market, ai.marketplaces.second"
    assert message in workspace.error()


def test_upstream_and_authored_sources_build_together(workspace):
    workspace.write({"tool/a": ""})
    workspace.catalog["default_hosts"] = ["claude"]
    workspace.add("market", {CLAUDE: marketplace("upstream-market")})
    assert list(workspace.build()) == ["claude/upstream-market", "claude/market"]
    workspace.add("other", {CLAUDE: marketplace("market")})
    assert "claude marketplace market has more than one source" in workspace.error()


def test_authoring_files_stay_out_of_the_packages(workspace):
    excluded = ["AGENTS.md", "tool/README.md", "tool/skills/AGENTS.md", "tool/skills/.evals/a/case.toml"]
    excluded += ["tool/skills/a/CLAUDE.md", "tool/skills/a/rule.mdc", "tool/.gitignore"]
    kept = ["tool/skills/a/SKILL.md", "tool/skills/a/references/README.md", "tool/claude/.mcp.json"]
    workspace.write({**dict.fromkeys(excluded, "x"), **dict.fromkeys(kept, "{}")})
    workspace.build()
    assert workspace.files("claude/market/plugins/tool") == sorted(
        [".claude-plugin/plugin.json", ".mcp.json", "skills/a/SKILL.md", "skills/a/references/README.md"]
    )


def test_templates_take_their_text_from_the_catalog(workspace):
    workspace.write({"tool/skills/a/SKILL.md.tmpl": "{{ source }}", "tool/skills/a/empty.md.tmpl": "{{ source }}"})
    workspace.catalog["rendered"] = {
        "market/tool/skills/a/SKILL.md.tmpl": "rendered\n",
        "market/tool/skills/a/empty.md.tmpl": " \n",
    }
    workspace.build()
    skill = workspace.output / "claude/market/plugins/tool/skills/a"
    assert [path.name for path in skill.iterdir()] == ["SKILL.md"]
    assert (skill / "SKILL.md").read_text() == "rendered\n"


@pytest.mark.parametrize(
    ("files", "rendered", "message"),
    [
        (["SKILL.md.tmpl"], {}, "no rendered text"),
        (["SKILL.md", "SKILL.md.tmpl"], {"market/tool/skills/a/SKILL.md.tmpl": "x"}, "is also a file"),
    ],
)
def test_rejects_a_template_without_one_result(workspace, files, rendered, message):
    workspace.write({f"tool/skills/a/{name}": "x" for name in files})
    workspace.catalog["rendered"] = rendered
    assert message in workspace.error()
