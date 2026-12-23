"""Tests for the public contract: extracted archives and a catalog in, trees out."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from workspace import CLAUDE, CODEX, PLUGIN, marketplace, snapshot

from ai_content.__main__ import main


def test_upstream_marketplace_is_copied_without_changes(workspace):
    files = {
        CLAUDE: marketplace(plugins=[("tool", "./plugins/tool")]),
        "plugins/tool/skills/a/SKILL.md": "text",
        "plugins/tool/run.sh": "#!/bin/sh\n",
        "plugins/tool/alias": ("skills/a",),
    }
    workspace.add("source", files, version="1.2.3")
    (workspace.sources / "source/plugins/tool/run.sh").chmod(0o775)
    assert workspace.build() == {"claude/market": {"tool": "plugins/tool"}}
    tree = workspace.output / "claude/market"
    assert (tree / CLAUDE).read_text() == files[CLAUDE]
    assert (tree / "plugins/tool/skills/a/SKILL.md").stat().st_mode & 0o777 == 0o644
    assert (tree / "plugins/tool/run.sh").stat().st_mode & 0o777 == 0o755
    assert os.readlink(tree / "plugins/tool/alias") == "skills/a"


def test_same_content_gives_identical_trees(workspace, tmp_path):
    workspace.add("source", {CLAUDE: marketplace(), "b": "b", "a/x": "x"}, hosts=["codex", "claude"])
    workspace.build(tmp_path / "one")
    (workspace.sources / "source/b").chmod(0o600)
    os.utime(workspace.sources / "source/b", (1, 1))
    previous = os.umask(0o077)
    try:
        workspace.build(tmp_path / "two")
    finally:
        os.umask(previous)
    for host in ("claude", "codex"):
        one, two = (snapshot(tmp_path / name / host / "market") for name in ("one", "two"))
        assert one
        assert one == two


@pytest.mark.parametrize(
    ("host", "files", "expected"),
    [
        ("codex", {CODEX: marketplace("codex-market"), CLAUDE: marketplace("claude-market")}, "codex-market"),
        ("codex", {CLAUDE: marketplace("claude-market")}, "claude-market"),
        ("claude", {CODEX: marketplace("codex-market"), CLAUDE: marketplace("claude-market")}, "claude-market"),
        ("antigravity", {CODEX: marketplace("codex-market"), "plugin.json": "{}"}, "codex-market"),
        ("cursor", {CLAUDE: marketplace("claude-market"), ".cursor-plugin/plugin.json": "{}"}, "claude-market"),
    ],
)
def test_host_uses_a_marketplace_that_it_can_read(workspace, host, files, expected):
    workspace.add("source", files, hosts=[host])
    assert workspace.build() == {f"{host}/{expected}": {"tool": "."}}


@pytest.mark.parametrize(
    ("host", "manifest"), [("antigravity", "plugin.json"), ("cursor", ".cursor-plugin/plugin.json")]
)
def test_plugin_that_a_host_cannot_read_is_an_error(workspace, host, manifest):
    workspace.add("source", {CLAUDE: marketplace()}, hosts=[host])
    assert f"plugin 'tool' has no {manifest}" in workspace.error()


@pytest.mark.parametrize(
    ("host", "manifest", "index", "expected"),
    [
        (
            "claude",
            PLUGIN,
            CLAUDE,
            {
                "name": "source",
                "owner": {"name": "owner"},
                "plugins": [{"name": "tool", "source": "./plugins/tool"}],
            },
        ),
        (
            "codex",
            ".codex-plugin/plugin.json",
            CODEX,
            {
                "name": "source",
                "interface": {"displayName": "source"},
                "plugins": [
                    {
                        "name": "tool",
                        "source": {"source": "local", "path": "./plugins/tool"},
                        "policy": {"installation": "AVAILABLE", "authentication": "ON_INSTALL"},
                        "category": "Productivity",
                    }
                ],
            },
        ),
    ],
)
def test_marketplace_is_generated_when_the_host_can_read_none(workspace, host, manifest, index, expected):
    workspace.add("source", {manifest: '{"name": "tool"}'}, hosts=[host])
    assert workspace.build() == {f"{host}/source": {"tool": "plugins/tool"}}
    assert workspace.json(f"{host}/source/{index}") == expected
    assert (workspace.output / host / "source/plugins/tool" / manifest).read_text() == '{"name": "tool"}'


def test_codex_local_source_object_is_relative(workspace):
    source = {"source": "local", "path": "./tool"}
    workspace.add("source", {CODEX: marketplace(plugins=[("tool", source)]), "tool/a": ""}, hosts=["codex"])
    assert workspace.build() == {"codex/market": {"tool": "tool"}}


@pytest.mark.parametrize(
    "source",
    [
        {"source": "github", "repo": "owner/other"},
        {"source": "npm", "package": "tool"},
        {"source": "local", "path": "./tool"},
        "https://example.com/tool.git",
        "owner/other",
        "/tool",
        "./../tool",
        "./tool/../../other",
        "./missing",
        None,
    ],
)
def test_source_that_is_not_a_folder_in_the_archive_is_rejected(workspace, source):
    workspace.add("source", {CLAUDE: marketplace(plugins=[("tool", source)]), "tool/a": ""})
    assert "'tool'" in workspace.error()


def test_live_source_is_allowed_only_when_it_is_not_selected(workspace):
    plugins = [("tool", "./tool"), ("live", {"source": "github", "repo": "owner/other"})]
    files = {CLAUDE: marketplace(plugins=plugins), "tool/a": ""}
    workspace.add("source", files, select={"tool": {}, "live": {"hosts": []}})
    assert workspace.build() == {"claude/market": {"tool": "tool"}}
    workspace.catalog["plugins"]["source"]["select"] = {"live": {}}
    assert "'live'" in workspace.error()


def test_selection_filters_hosts_and_reports_a_missing_plugin(workspace):
    select = {"tool": {"hosts": ["codex", "cursor"]}}
    workspace.add("source", {CLAUDE: marketplace()}, hosts=["claude", "codex"], select=select)
    assert list(workspace.build()) == ["codex/market"]
    workspace.catalog["plugins"]["source"]["select"] = {"other": {}}
    assert "no plugin other" in workspace.error()


@pytest.mark.parametrize(
    ("files", "message"),
    [
        ({"link": ("/etc/passwd",)}, "absolute link target"),
        ({"link": ("../outside",)}, "leaves the package"),
        ({"d/e/f": "", "d/e/up": ("../..",), "link": ("d/e/up/../outside",)}, "leaves the package"),
        ({"d/e/f": "", "d/e/up": ("../..",), "link": ("d/e/UP/../outside",)}, "not in the package"),
        ({"a": ("b",), "b": ("a",)}, "link loop"),
        ({"tool/link": ("../shared/a",), "shared/a": ""}, "leaves the package"),
    ],
    ids=["absolute", "parent", "through-link", "through-case-variant", "loop", "out-of-the-plugin-folder"],
)
def test_link_that_leaves_its_plugin_is_rejected(workspace, files, message):
    workspace.add("source", {CLAUDE: marketplace(plugins=[("tool", "./tool")]), "tool/a": "", **files})
    assert message in workspace.error()


def test_error_in_one_source_writes_nothing(workspace):
    workspace.add("bad", {CLAUDE: marketplace("bad-market")})
    workspace.add("other", {CLAUDE: marketplace("other-market"), "file": "old"})
    workspace.build()
    (workspace.sources / "other/file").write_text("new")
    (workspace.sources / "bad" / CLAUDE).write_text("{")
    assert "ai.plugins.bad: .claude-plugin/marketplace.json is not valid JSON" in workspace.error()


def test_only_changed_trees_are_replaced(workspace):
    workspace.add("source", {CLAUDE: marketplace(), "file": "old", "gone": ""})
    workspace.build()
    tree = workspace.output / "claude/market"
    inode = tree.stat().st_ino
    (tree / "__pycache__").mkdir()
    (tree / "__pycache__/x.pyc").write_bytes(b"")
    workspace.build()
    assert tree.stat().st_ino == inode

    (tree / "file").write_text("edited")
    workspace.build()
    assert (tree / "file").read_text() == "old"

    (workspace.sources / "source/file").write_text("new")
    (workspace.sources / "source/gone").unlink()
    workspace.build()
    assert (tree / "file").read_text() == "new"
    assert sorted(path.name for path in tree.iterdir()) == [".claude-plugin", "file"]
    assert sorted(path.name for path in workspace.output.iterdir()) == ["claude"]


def test_next_run_finishes_a_replacement_that_failed(workspace, monkeypatch, capsys):
    workspace.add("source", {CLAUDE: marketplace(), "file": "old"})
    workspace.build()
    (workspace.sources / "source/file").write_text("new")

    def fail(*_):
        raise OSError("disk full")

    with monkeypatch.context() as patch:
        patch.setattr(Path, "rename", fail)
        assert main(workspace.arguments()) == 1
    assert "disk full" in capsys.readouterr().err
    workspace.build()
    assert (workspace.output / "claude/market/file").read_text() == "new"
    assert [path.name for path in workspace.output.iterdir()] == ["claude"]


def test_symlinked_host_folder_is_refused(workspace, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    workspace.output.mkdir()
    (workspace.output / "claude").symlink_to(outside)
    workspace.add("source", {CLAUDE: marketplace()})
    assert "is a symlink" in workspace.error()
    assert list(outside.iterdir()) == []


def test_symlink_at_the_target_is_replaced_and_not_followed(workspace, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep").touch()
    (workspace.output / "claude").mkdir(parents=True)
    (workspace.output / "claude/market").symlink_to(outside)
    workspace.add("source", {CLAUDE: marketplace()})
    workspace.build()
    assert not (workspace.output / "claude/market").is_symlink()
    assert [path.name for path in outside.iterdir()] == ["keep"]


def test_read_only_folder_from_a_plugin_does_not_block_updates(workspace):
    workspace.add("source", {CLAUDE: marketplace(), "file": "old"})
    workspace.build()
    cache = workspace.output / "claude/market/cache/inner"
    cache.mkdir(parents=True)
    (cache / "x").touch()
    cache.chmod(0o555)
    cache.parent.chmod(0o555)
    (workspace.sources / "source/file").write_text("new")
    workspace.build()
    assert sorted(path.name for path in workspace.output.iterdir()) == ["claude"]
    assert (workspace.output / "claude/market/file").read_text() == "new"


def test_sources_with_the_same_marketplace_name_are_an_error(workspace):
    workspace.add("one", {CLAUDE: marketplace()})
    workspace.add("two", {CLAUDE: marketplace()})
    message = "claude marketplace market has more than one source: ai.plugins.one, ai.plugins.two"
    assert message in workspace.error()


def test_antigravity_plugin_name_in_two_marketplaces_is_an_error(workspace):
    for name in ("one", "two"):
        files = {CLAUDE: marketplace(name), "plugin.json": '{"name": "tool"}'}
        workspace.add(name, files, hosts=["claude", "antigravity"])
    assert "antigravity plugin tool has more than one source" in workspace.error()


def test_source_that_is_not_installed_is_not_read(workspace):
    workspace.add("source", {}, installation_method="none")
    assert workspace.build() == {}


def test_selected_source_without_a_folder_is_an_error(workspace):
    workspace.add("source", {})
    assert "Run chezmoi apply --exclude scripts" in workspace.error()


@pytest.mark.parametrize(
    ("keys", "message"),
    [
        ({"hosts": ["emacs"]}, "hosts"),
        ({"polcy": "remove"}, "unknown keys polcy"),
        ({"kind": "skills"}, "must name each skill"),
        ({"enabled": False}, "ai.plugins.source: unknown keys enabled"),
        ({"installation_method": "none", "instalation_method": "x"}, "instalation_method"),
        ({"kind": "other"}, "unknown kind"),
        ({"select": {"tool": True}}, "tool must be a table"),
        ({"select": {"tool": {"enabled": True}}}, "ai.plugins.source.select.tool: unknown keys enabled"),
        ({"installation_method": "other"}, "installation_method"),
    ],
)
def test_invalid_declaration_is_rejected(workspace, keys, message):
    workspace.add("source", {CLAUDE: marketplace()}, **keys)
    assert message in workspace.error()


@pytest.mark.parametrize("name", ["../evil", ".", "a/b", "UPPER", "", None])
def test_marketplace_name_must_be_a_safe_folder_name(workspace, name):
    workspace.add("source", {CLAUDE: marketplace(name)})
    assert "invalid name" in workspace.error()


def test_source_name_must_be_a_safe_folder_name(workspace):
    workspace.add("source", {CLAUDE: marketplace()})
    workspace.catalog["plugins"] = {"../source": workspace.catalog["plugins"]["source"]}
    assert "invalid name" in workspace.error()


def _start(arguments, **options):
    """Start as apply does: no installed package and no site-packages."""
    environment = {"PYTHONPATH": str(Path(__file__).resolve().parents[1]), "HOME": os.environ["HOME"], "PATH": ""}
    environment.update(options.pop("env", {}))
    command = [sys.executable, "-S", "-B", "-m", "ai_content", *arguments]
    return subprocess.run(command, env=environment, capture_output=True, text=True, check=True, **options)


def test_default_hosts_come_from_the_catalog_on_stdin(workspace):
    workspace.add("source", {CLAUDE: marketplace()})
    del workspace.catalog["plugins"]["source"]["hosts"]
    workspace.catalog["default_hosts"] = ["codex"]
    arguments = workspace.arguments()
    arguments[arguments.index("--catalog") + 1] = "-"
    _start(arguments, input=json.dumps(workspace.catalog))
    assert (workspace.output / "codex/market").is_dir()


def test_unicode_file_name_does_not_depend_on_the_locale(workspace):
    workspace.add("source", {CLAUDE: marketplace(), "caf\u00e9 \U0001fae9.md": "x"})
    names = []
    for locale in ({"LC_ALL": "C.UTF-8"}, {"PYTHONUTF8": "1", "LC_ALL": "POSIX"}):
        _start(workspace.arguments(), env=locale)
        names.append(sorted(os.listdir(os.fsencode(workspace.output / "claude/market"))))
    assert "caf\u00e9 \U0001fae9.md".encode() in names[0]
    assert names[0] == names[1]


@pytest.mark.parametrize(
    "text", ["[]", "{", "{}", '{"plugins": []}', '{"ai": {"plugins": {}}}', '{"plugins": {"x": {}}}']
)
def test_invalid_catalog_fails_without_output(workspace, capsys, text):
    arguments = workspace.arguments()
    (workspace.root / "catalog.json").write_text(text)
    assert main(arguments) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith("ai-content: ")
    assert not workspace.output.exists()


@pytest.mark.parametrize(
    ("manifest", "message"),
    [
        ({"name": "m", "plugins": []}, "has no plugins"),
        ({"name": "m", "plugins": [{"name": "a", "source": "./"}, {"name": "a", "source": "./"}]}, "duplicate"),
        ({"name": "m", "metadata": {"pluginRoot": "./x"}, "plugins": [{"name": "a", "source": "./"}]}, "pluginRoot"),
        ({"name": "m", "plugins": {}}, "must be a list"),
        ([], "must contain an object"),
    ],
)
def test_marketplace_that_cannot_be_used_is_rejected(workspace, manifest, message):
    workspace.add("source", {CLAUDE: json.dumps(manifest)})
    assert message in workspace.error()


def test_source_without_marketplace_or_manifest_is_rejected(workspace):
    workspace.add("source", {"README.md": ""})
    assert "no marketplace or plugin manifest" in workspace.error()
