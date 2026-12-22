"""Tests for the public contract: authored folders and a catalog in, host trees and a report out."""

import gzip
import hashlib
import io
import json
import os
import re
import tarfile
from typing import Any, Dict

import pytest

from ai_content.__main__ import main

HOSTS = ["antigravity", "claude", "codex", "cursor"]
CLAUDE = ".claude-plugin/marketplace.json"
CODEX = ".agents/plugins/marketplace.json"
MANIFESTS = {
    "antigravity": "plugin.json",
    "claude": ".claude-plugin/plugin.json",
    "codex": ".codex-plugin/plugin.json",
    "cursor": ".cursor-plugin/plugin.json",
}


@pytest.fixture(autouse=True)
def _temporary_home(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))


class Workspace:
    def __init__(self, root):
        self.authored, self.archives, self.output = root / "authored", root / "archives", root / "output"
        self.catalog_file = root / "catalog.json"
        self.authored.mkdir()
        self.archives.mkdir()
        self.catalog: Dict[str, Any] = {
            "default_hosts": list(HOSTS),
            "marketplaces": {"market": {"authored": True, "owner": "someone", "display_name": "The market"}},
            "authored_plugins": {},
            "plugins": {},
        }

    def write(self, files, marketplace="market"):
        for path, content in files.items():
            file = self.authored / marketplace / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(content.encode() if isinstance(content, str) else content)

    def declare(self, plugin, marketplace="market", **keys):
        self.catalog["authored_plugins"].setdefault(marketplace, {})[plugin] = keys

    def files(self, path):
        root = self.output / path
        return sorted(item.relative_to(root).as_posix() for item in root.rglob("*") if not item.is_dir())

    def json(self, path):
        return json.loads((self.output / path).read_text(encoding="utf-8"))


@pytest.fixture
def workspace(tmp_path):
    return Workspace(tmp_path)


@pytest.fixture
def build(workspace, capsys):
    def run(output=None, authored=True):
        workspace.catalog_file.write_text(json.dumps(workspace.catalog))
        arguments = [
            "build",
            "--catalog",
            str(workspace.catalog_file),
            "--archives",
            str(workspace.archives),
            "--locks",
            str(workspace.archives),
            "--output",
            str(output or workspace.output),
        ]
        code = main(arguments + (["--authored", str(workspace.authored)] if authored else []))
        report = json.loads(capsys.readouterr().out)
        assert code == (1 if report["errors"] else 0)
        return report

    return run


def _errors(report):
    return {error["source"]: error["message"] for error in report["errors"]}


def _error(report):
    ((source, message),) = _errors(report).items()
    assert source == "ai.marketplaces.market"
    return message


def test_one_source_gives_one_tree_for_each_host(workspace, build):
    workspace.write({"tool/skills/a/SKILL.md": "a", "tool/scripts/run.sh": "#!/bin/sh\n"})
    (workspace.authored / "market/tool/scripts/run.sh").chmod(0o755)
    workspace.declare("tool", description="Does work.", author="writer")
    report = build()

    assert report["errors"] == []
    assert [package.pop("digest") != "" for package in report["packages"]] == [True] * 4
    assert report["packages"] == [
        {
            "source": "ai.marketplaces.market",
            "host": host,
            "marketplace": "market",
            "generated": True,
            "path": f"{host}/market",
            "changed": True,
            "pins": None,
            "plugins": [{"name": "tool", "path": "plugins/tool"}],
        }
        for host in HOSTS
    ]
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


def test_folder_without_declaration_or_skills_gets_a_plain_manifest(workspace, build):
    workspace.write({"tool/.gitkeep": ""})
    assert build()["errors"] == []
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


def test_files_that_apply_does_not_deploy_are_left_out(workspace, build):
    ignored = [
        "AGENTS.md",
        "tool/README.md",
        "tool/.gitkeep",
        ".DS_Store",
        "tool/skills/.DS_Store",
        "tool/skills/AGENTS.md",
        "tool/skills/.evals/case/input.md",
        "tool/skills/a/CLAUDE.md",
        "tool/skills/a/scripts/__pycache__/x.cpython-38.pyc",
        "tool/skills/a/scripts/x.pyc",
        "tool/skills/a/expected_output/result",
        "tool/skills/a/test_data.toml",
    ]
    kept = ["tool/skills/a/SKILL.md", "tool/skills/a/references/README.md"]
    workspace.write(dict.fromkeys([*ignored, *kept], "x"))
    workspace.catalog["default_hosts"] = ["claude"]
    assert build()["errors"] == []
    assert workspace.files("claude/market/plugins/tool") == [
        ".claude-plugin/plugin.json",
        "skills/a/SKILL.md",
        "skills/a/references/README.md",
    ]


def test_host_skills_go_only_to_their_host(workspace, build):
    workspace.write(
        {"tool/skills/a/SKILL.md": "a", "tool/claude/skills/b/SKILL.md": "b", "tool/codex/skills/c/SKILL.md": "c"}
    )
    assert build()["errors"] == []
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


def test_host_skill_with_the_name_of_a_shared_skill_is_rejected(workspace, build):
    workspace.write({"tool/skills/a/SKILL.md": "a", "tool/claude/skills/a/SKILL.md": "b"})
    assert "duplicate path 'skills/a" in _error(build())


@pytest.mark.parametrize("link", ["claude", "claude/skills"])
def test_linked_host_skills_folder_is_rejected(workspace, build, link):
    workspace.write({"tool/real/skills/b/SKILL.md": ""})
    path = workspace.authored / "market/tool" / link
    path.parent.mkdir(parents=True, exist_ok=True)
    path.symlink_to(workspace.authored / "market/tool/real")
    assert "claude/skills must be a folder" in _error(build())


def test_host_dirs_folder_is_the_package_of_its_host_only(workspace, build):
    workspace.write(
        {"tool/shared": "s", "tool/for-codex/skills/c/SKILL.md": "c", "tool/for-codex/README.md": "package"}
    )
    workspace.declare("tool", host_dirs={"codex": "for-codex"}, hosts=["claude", "codex"])
    assert build()["errors"] == []
    assert workspace.files("codex/market/plugins/tool") == [
        ".codex-plugin/plugin.json",
        "README.md",
        "skills/c/SKILL.md",
    ]
    assert workspace.files("claude/market/plugins/tool") == [".claude-plugin/plugin.json", "shared"]


@pytest.mark.parametrize(
    ("files", "message"),
    [
        ({"tool/shared": ""}, "package folder 'for-codex' is missing"),
        ({"tool/for-codex/a": "", "tool/codex/skills/c/SKILL.md": ""}, "codex is outside"),
        ({"tool/for-codex/a": "", "tool/codex/notes": ""}, "codex is outside"),
        ({"tool/for-codex/a": "", "tool/.codex-plugin/plugin.json": "{}"}, ".codex-plugin/plugin.json is outside"),
    ],
)
def test_host_dirs_must_not_lose_content(workspace, build, files, message):
    workspace.write(files)
    # The folder is checked also when its host is not selected.
    workspace.declare("tool", host_dirs={"codex": "for-codex"}, hosts=["claude"])
    assert message in _error(build())


def test_host_folder_can_be_the_package_folder(workspace, build):
    workspace.write({"tool/codex/skills/c/SKILL.md": "", "tool/.codex-plugin/plugin.json": "{}"})
    workspace.declare("tool", host_dirs={"codex": "codex"}, hosts=["codex"])
    assert build()["errors"] == []
    assert workspace.files("codex/market/plugins/tool") == [".codex-plugin/plugin.json", "skills/c/SKILL.md"]


def test_native_manifest_is_unchanged_and_stays_with_its_host(workspace, build):
    native = {path: f'{{"name": "tool", "native": "{host}", "skills": "./skills"}}' for host, path in MANIFESTS.items()}
    workspace.write({**{f"tool/{path}": content for path, content in native.items()}, "tool/skills/a/SKILL.md": ""})
    assert build()["errors"] == []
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
def test_invalid_native_manifest_is_rejected(workspace, build, manifest, message):
    workspace.write({"tool/.claude-plugin/plugin.json": manifest, "tool/skills/a/SKILL.md": "", "tool/file": ""})
    assert message in _error(build())


def test_deselected_content_is_left_out(workspace, build):
    workspace.write(
        {
            "tool/skills/keep/SKILL.md": "",
            "tool/skills/gone/SKILL.md": "",
            "tool/claude/skills/host-gone/SKILL.md": "",
            "off/skills/a/SKILL.md": "",
            "elsewhere/skills/a/SKILL.md": "",
            "here/skills/a/SKILL.md": "",
        }
    )
    workspace.catalog["environment"] = "work"
    workspace.catalog["marketplaces"]["market"]["hosts"] = ["claude", "codex"]
    workspace.declare("tool", hosts=["claude", "cursor"], skills={"gone": "absent", "host-gone": "absent"})
    workspace.declare("off", enabled=False)
    workspace.declare("elsewhere", environments=["home"])
    workspace.declare("here", environments=["home", "work"], hosts=["claude"])
    report = build()
    assert report["errors"] == []
    assert [(package["host"], [plugin["name"] for plugin in package["plugins"]]) for package in report["packages"]] == [
        ("claude", ["here", "tool"])
    ]
    assert workspace.files("claude/market/plugins/tool") == [".claude-plugin/plugin.json", "skills/keep/SKILL.md"]
    assert sorted(path.name for path in workspace.output.iterdir()) == [".lock", "claude"]


def test_version_and_bytes_depend_only_on_the_package_content(workspace, build, tmp_path):
    workspace.write({"tool/skills/a/SKILL.md": "a", "tool/README.md": "one"})
    workspace.catalog["default_hosts"] = ["claude"]

    def result(name):
        assert build(tmp_path / name)["errors"] == []
        root = tmp_path / name / "claude/market"
        files = {path.relative_to(root).as_posix(): path.read_bytes() for path in root.rglob("*") if path.is_file()}
        return json.loads(files["plugins/tool/.claude-plugin/plugin.json"])["version"], files

    first = result("first")
    workspace.write({"tool/README.md": "two", "tool/.gitkeep": ""})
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
        ({"policy": "purge"}, "policy"),
        ({"host_paths": {}}, "unknown keys host_paths"),
        ({"authored": "yes"}, "authored must be true or false"),
    ],
)
def test_invalid_marketplace_is_rejected(workspace, build, keys, message):
    workspace.write({"tool/a": ""})
    workspace.catalog["marketplaces"]["market"].update(keys)
    report = build()
    assert message in _error(report)
    assert report["packages"] == []


@pytest.mark.parametrize(
    ("keys", "message"),
    [
        ({"descripton": "x"}, "unknown keys descripton"),
        ({"description": 1}, "description must be a string"),
        ({"author": None}, "author must be a string"),
        ({"enabled": "false"}, "enabled must be true or false"),
        ({"hosts": ["emacs"]}, "hosts"),
        ({"hosts": "claude"}, "hosts"),
        ({"environments": "work"}, "environments must be a list"),
        ({"host_dirs": {"emacs": "x"}}, "unknown keys emacs"),
        ({"host_dirs": {"codex": "../x"}}, "invalid name"),
        ({"host_dirs": {"codex": ".codex-plugin"}}, "invalid name"),
        ({"host_dirs": {"codex": "skills"}}, "cannot be 'skills'"),
        ({"host_dirs": {"codex": "claude"}}, "cannot be 'claude'"),
        ({"skills": {"A": "absent"}}, "invalid name 'A'"),
        ({"skills": {"typo": "absent"}}, "no skill folder for the absent skills typo"),
        ({"policy": "purge"}, "policy"),
        ({"skills": {"a": "gone"}}, "must be present or absent"),
        ({"skills": ["a"]}, "skills must be a table"),
    ],
)
def test_invalid_plugin_declaration_is_rejected(workspace, build, keys, message):
    workspace.write({"tool/a": ""})
    workspace.declare("tool", **keys)
    assert message in _error(build())
    assert not (workspace.output / "claude").exists()


@pytest.mark.parametrize(
    ("files", "message"),
    [
        ({"Tool/a": ""}, "invalid name 'Tool'"),
        ({"tool/skills/Bad_Name/SKILL.md": ""}, "invalid name 'Bad_Name'"),
        ({"stray": "", "tool/a": ""}, "can contain only folders, found stray"),
        ({"tool/README": "", "tool/readme": ""}, "differ only in case"),
        ({"tool/Skills/a/SKILL.md": ""}, "'Skills' must be 'skills'"),
        ({"tool/Claude/a": ""}, "'Claude' must be 'claude'"),
        ({"tool/.Codex-Plugin/plugin.json": ""}, "'.Codex-Plugin' must be '.codex-plugin'"),
    ],
)
def test_invalid_source_is_rejected(workspace, build, files, message, tmp_path):
    (tmp_path / "case").touch()
    if len({path.lower() for path in files}) < len(files) and (tmp_path / "CASE").exists():
        pytest.skip("this file system ignores case")
    workspace.write(files)
    assert message in _error(build())


@pytest.mark.parametrize(
    ("target", "message"),
    [
        ("/etc/passwd", "absolute link target"),
        ("../other/a", "leaves the package"),
    ],
)
def test_link_that_leaves_the_plugin_is_rejected(workspace, build, target, message):
    workspace.write({"tool/a": "", "other/a": ""})
    (workspace.authored / "market/tool/link").symlink_to(target)
    assert message in _error(build())


@pytest.mark.parametrize("target", ["../missing", "../codex/only", "../skills/gone"])
def test_link_without_a_target_in_the_package_is_rejected(workspace, build, target):
    workspace.write({"tool/codex/only": "", "tool/skills/gone/SKILL.md": "", "tool/d/a": ""})
    (workspace.authored / "market/tool/d/link").symlink_to(target)
    workspace.declare("tool", hosts=["claude"], skills={"gone": "absent"})
    assert "has no target in the claude package" in _error(build())


def test_linked_skill_folder_is_a_skill(workspace, build):
    workspace.write({"tool/shared/a/SKILL.md": "a", "tool/skills/.gitkeep": ""})
    (workspace.authored / "market/tool/skills/a").symlink_to("../shared/a")
    assert build()["errors"] == []
    package = workspace.output / "codex/market/plugins/tool"
    assert os.readlink(package / "skills/a") == "../shared/a"
    assert workspace.json("codex/market/plugins/tool/.codex-plugin/plugin.json")["interface"]["capabilities"] == ["a"]


def test_linked_plugin_folder_is_rejected(workspace, build):
    workspace.write({"tool/a": ""})
    (workspace.authored / "market/other").symlink_to("tool")
    assert "can contain only folders, found other" in _error(build())


@pytest.mark.skipif(os.geteuid() == 0, reason="root can read each file")
@pytest.mark.parametrize(("path", "mode"), [("market/tool/a", 0o000), ("market", 0o600)])
def test_unreadable_source_fails_only_its_marketplace(workspace, build, path, mode):
    workspace.catalog["marketplaces"]["second"] = {"authored": True}
    workspace.write({"tool/a": ""})
    workspace.write({"other/a": ""}, marketplace="second")
    target = workspace.authored / path
    previous = target.stat().st_mode
    target.chmod(mode)
    try:
        report = build()
    finally:
        target.chmod(previous)
    assert "Permission denied" in _error(report)
    assert {package["marketplace"] for package in report["packages"]} == {"second"}


@pytest.mark.parametrize("policy", ["remove", "ignore"])
def test_plugin_is_built_only_with_the_install_policy(workspace, build, policy):
    workspace.write({"tool/a": "", "kept/a": ""})
    workspace.declare("tool", policy=policy)
    workspace.declare("kept", policy="install")
    report = build()
    assert report["errors"] == []
    # Claude Code reads the tree in place, so an ignored plugin must stay in it.
    expected = ["kept", "tool"] if policy == "ignore" else ["kept"]
    assert [plugin["name"] for plugin in report["packages"][0]["plugins"]] == expected


def test_link_that_leaves_the_package_after_a_move_is_rejected(workspace, build):
    workspace.write({"tool/shared": "", "tool/claude/skills/a/SKILL.md": ""})
    (workspace.authored / "market/tool/claude/skills/a/shared").symlink_to("../../../shared")
    assert "leaves the package" in _error(build())


def test_linked_skills_folder_is_rejected(workspace, build):
    workspace.write({"tool/shared/a/SKILL.md": ""})
    (workspace.authored / "market/tool/skills").symlink_to("shared")
    assert "skills must be a folder" in _error(build())


def test_missing_folders_are_errors(workspace, build):
    workspace.declare("ghost", enabled=False)
    assert "no folder" in _error(build())
    workspace.write({"tool/a": ""})
    assert "no folder for the declared plugins ghost" in _error(build())


def test_content_without_an_authored_marketplace_is_an_error(workspace, build):
    workspace.write({"tool/a": ""})
    workspace.write({"lost/a": ""}, marketplace="undeclared")
    workspace.declare("tool", marketplace="typo")
    errors = _errors(build())
    assert sorted(errors) == ["ai.marketplaces.typo", "ai.marketplaces.undeclared"]
    assert "has no authored marketplace" in errors["ai.marketplaces.typo"]
    assert "has no authored marketplace" in errors["ai.marketplaces.undeclared"]
    assert (workspace.output / "claude/market").is_dir()


@pytest.mark.parametrize("policy", ["remove", "ignore"])
def test_marketplaces_that_are_not_built_are_not_read(workspace, build, policy):
    workspace.catalog["marketplaces"] = {
        "market": {"authored": True, "policy": policy},
        "public": {"source_type": "public", "plugins": {"x": {}}},
    }
    workspace.declare("tool")
    assert build() == {"errors": [], "folders": [], "packages": []}


def test_authored_marketplaces_are_not_built_without_the_argument(workspace, build):
    workspace.write({"tool/a": ""})
    assert build(authored=False) == {"errors": [], "folders": [], "packages": []}


def test_missing_default_hosts_is_an_error(workspace, build):
    workspace.write({"tool/a": ""})
    del workspace.catalog["default_hosts"]
    assert "ai.default_hosts is not set" in _error(build())


def test_missing_authored_directory_fails_the_build(workspace, capsys):
    workspace.catalog_file.write_text(json.dumps(workspace.catalog))
    arguments = ["build", "--catalog", str(workspace.catalog_file), "--archives", str(workspace.archives)]
    arguments += ["--locks", str(workspace.archives)]
    absent = str(workspace.authored / "absent")
    assert main([*arguments, "--output", str(workspace.output), "--authored", absent]) == 1
    assert "no folder" in capsys.readouterr().err


def test_plugin_name_in_two_marketplaces_fails_both(workspace, build):
    workspace.catalog["marketplaces"]["second"] = {"authored": True}
    workspace.catalog["marketplaces"]["third"] = {"authored": True}
    workspace.write({"tool/a": ""})
    workspace.write({"tool/a": ""}, marketplace="second")
    workspace.write({"other/a": ""}, marketplace="third")
    report = build()
    assert sorted(_errors(report)) == ["ai.marketplaces.market", "ai.marketplaces.second"]
    assert all("duplicate authored plugin 'tool'" in message for message in _errors(report).values())
    assert {package["marketplace"] for package in report["packages"]} == {"third"}


def test_failed_marketplace_keeps_its_last_good_tree_and_others_continue(workspace, build):
    workspace.catalog["marketplaces"]["second"] = {"authored": True}
    workspace.write({"tool/a": "good"})
    workspace.write({"other/a": "old"}, marketplace="second")
    build()
    workspace.write({"tool/a": "new"})
    workspace.write({"other/a": "new"}, marketplace="second")
    workspace.declare("tool", unknown=True)
    assert "unknown keys" in _error(build())
    assert (workspace.output / "claude/market/plugins/tool/a").read_text() == "good"
    assert (workspace.output / "claude/second/plugins/other/a").read_text() == "new"


def test_unchanged_tree_is_not_replaced(workspace, build):
    workspace.write({"tool/a": ""})
    build()
    assert [package["changed"] for package in build()["packages"]] == [False] * 4


def _upstream(workspace, name, marketplace):
    buffer = io.BytesIO()
    index = json.dumps({"name": marketplace, "plugins": [{"name": "up", "source": "./"}]}).encode()
    with tarfile.open(fileobj=buffer, mode="w") as archive:
        info = tarfile.TarInfo(f"top/{CLAUDE}")
        info.size = len(index)
        archive.addfile(info, io.BytesIO(index))
    data = gzip.compress(buffer.getvalue())
    (workspace.archives / f"{name}.tar.gz").write_bytes(data)
    workspace.catalog["plugins"][name] = {
        "installation_method": "chezmoi_external",
        "repo": "owner/repo",
        "ref": "a" * 40,
        "sha256": hashlib.sha256(data).hexdigest(),
        "hosts": ["claude"],
    }
    workspace.catalog_file.write_text(json.dumps(workspace.catalog))
    paths = {"--catalog": workspace.catalog_file, "--archives": workspace.archives, "--locks": workspace.archives}
    assert main(["lock", *(str(item) for pair in paths.items() for item in pair)]) == 0


def test_upstream_source_with_the_same_path_collides(workspace, build):
    workspace.write({"tool/a": ""})
    _upstream(workspace, "market", "market")
    report = build()
    assert sorted(_errors(report)) == ["ai.marketplaces.market", "market"]
    assert all("all build claude/market" in message for message in _errors(report).values())
    assert report["packages"] == []


def test_upstream_and_authored_sources_build_together(workspace, build):
    workspace.write({"tool/a": ""})
    workspace.catalog["default_hosts"] = ["claude"]
    _upstream(workspace, "market", "upstream-market")
    report = build()
    assert report["errors"] == []
    assert [(package["source"], package["path"]) for package in report["packages"]] == [
        ("market", "claude/upstream-market"),
        ("ai.marketplaces.market", "claude/market"),
    ]
