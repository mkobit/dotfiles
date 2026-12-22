"""Tests for the public contract: archives and a catalog in, trees and a report out."""

import gzip
import hashlib
import io
import json
import os
import subprocess
import sys
import tarfile
import time
from pathlib import Path

import pytest

from ai_content.__main__ import main

REF = "a" * 40
CLAUDE = ".claude-plugin/marketplace.json"
CODEX = ".agents/plugins/marketplace.json"


@pytest.fixture(autouse=True)
def _temporary_home(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))


def _member(name, data=b"", kind=tarfile.REGTYPE, mode=0o644, link="", mtime=0):
    info = tarfile.TarInfo(name)
    info.type, info.mode, info.linkname, info.mtime, info.size = kind, mode, link, mtime, len(data)
    return info, data


def _link(name, target):
    return _member(name, kind=tarfile.SYMTYPE, link=target)


def _tar(members):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for info, data in members:
            archive.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


def _marketplace(name="market", plugins=(("tool", "./"),)):
    return json.dumps({"name": name, "plugins": [{"name": n, "source": s} for n, s in plugins]}).encode()


def _files(files):
    return [_member(f"top/{path}", data) for path, data in files.items()]


class Workspace:
    def __init__(self, root):
        self.archives, self.output, self.plugins = root / "archives", root / "output", {}
        self.locks = root / "locks"
        self.catalog = root / "catalog.json"
        self.archives.mkdir()

    def add(self, name, members, **keys):
        data = _tar(members)
        (self.archives / f"{name}.tar.gz").write_bytes(data)
        self.plugins[name] = {
            "installation_method": "chezmoi_external",
            "repo": "owner/repo",
            "ref": REF,
            "sha256": hashlib.sha256(data).hexdigest(),
            "hosts": ["claude"],
            **keys,
        }

    def arguments(self, output=None, command="build"):
        self.catalog.write_text(json.dumps({"plugins": self.plugins}))
        paths = {"--catalog": self.catalog, "--archives": self.archives, "--locks": self.locks}
        if command == "build":
            paths["--output"] = output or self.output
        return [command, *(str(item) for pair in paths.items() for item in pair)]


@pytest.fixture
def workspace(tmp_path):
    return Workspace(tmp_path)


@pytest.fixture
def build(workspace, capsys):
    def run(output=None, lock=True):
        # These tests are not about approval, so approve each source that has a valid archive.
        if lock:
            main(workspace.arguments(command="lock"))
            capsys.readouterr()
        code = main(workspace.arguments(output))
        out = capsys.readouterr().out
        report = json.loads(out)
        assert code == (1 if report["errors"] else 0)
        return report

    return run


def _error(report):
    (error,) = report["errors"]
    return error["message"]


def _snapshot(root):
    return {
        path.relative_to(root).as_posix(): (
            oct(path.lstat().st_mode),
            os.readlink(path) if path.is_symlink() else path.read_bytes() if path.is_file() else None,
        )
        for path in root.rglob("*")
        if path.name != ".lock"
    }


def test_upstream_marketplace_is_copied_without_changes(workspace, build):
    members = [
        *_files(
            {CLAUDE: _marketplace(plugins=[("tool", "./plugins/tool")]), "plugins/tool/skills/a/SKILL.md": b"text"}
        ),
        _member("top/plugins/tool/run.sh", b"#!/bin/sh\n", mode=0o775),
        _link("top/plugins/tool/alias", "skills/a"),
    ]
    workspace.add("source", members, version="1.2.3")
    report = build()
    digest = report["packages"][0].pop("digest")
    assert len(digest) == 64
    assert report == {
        "errors": [],
        "packages": [
            {
                "source": "source",
                "host": "claude",
                "marketplace": "market",
                "generated": False,
                "path": "claude/market",
                "changed": True,
                "pins": {
                    "repo": "owner/repo",
                    "ref": REF,
                    "sha256": workspace.plugins["source"]["sha256"],
                    "version": "1.2.3",
                },
                "plugins": [{"name": "tool", "path": "plugins/tool"}],
            }
        ],
    }
    tree = workspace.output / "claude/market"
    assert (tree / CLAUDE).read_bytes() == _marketplace(plugins=[("tool", "./plugins/tool")])
    assert (tree / "plugins/tool/skills/a/SKILL.md").stat().st_mode & 0o777 == 0o644
    assert (tree / "plugins/tool/run.sh").stat().st_mode & 0o777 == 0o755
    assert os.readlink(tree / "plugins/tool/alias") == "skills/a"


def test_same_content_gives_identical_trees(workspace, build, tmp_path):
    files = {CLAUDE: _marketplace(), "b": b"b", "a/x": b"x"}
    hosts = ["codex", "claude"]
    workspace.add("source", _files(files), hosts=hosts)
    first = build(tmp_path / "one")
    reordered = [_member(f"other/{path}", data, mtime=99, mode=0o600) for path, data in reversed(list(files.items()))]
    workspace.add("source", reordered, hosts=hosts[::-1])
    previous = os.umask(0o077)
    try:
        second = build(tmp_path / "two")
    finally:
        os.umask(previous)
    assert [item["digest"] for item in first["packages"]] == [item["digest"] for item in second["packages"]]
    assert [item["host"] for item in second["packages"]] == ["claude", "codex"]
    one, two = _snapshot(tmp_path / "one/claude/market"), _snapshot(tmp_path / "two/claude/market")
    assert one == two


@pytest.mark.parametrize(
    ("host", "files", "expected"),
    [
        ("codex", {CODEX: _marketplace("codex-market"), CLAUDE: _marketplace("claude-market")}, "codex-market"),
        ("codex", {CLAUDE: _marketplace("claude-market")}, "claude-market"),
        ("claude", {CODEX: _marketplace("codex-market"), CLAUDE: _marketplace("claude-market")}, "claude-market"),
        ("antigravity", {CODEX: _marketplace("codex-market")}, "codex-market"),
        ("cursor", {CLAUDE: _marketplace("claude-market")}, "claude-market"),
    ],
)
def test_host_uses_a_marketplace_that_it_can_read(workspace, build, host, files, expected):
    workspace.add("source", _files(files), hosts=[host])
    (package,) = build()["packages"]
    assert (package["path"], package["generated"]) == (f"{host}/{expected}", False)


@pytest.mark.parametrize(
    ("host", "manifest", "index", "expected"),
    [
        (
            "claude",
            ".claude-plugin/plugin.json",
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
def test_marketplace_is_generated_when_the_host_can_read_none(workspace, build, host, manifest, index, expected):
    workspace.add("source", _files({manifest: b'{"name": "tool"}'}), hosts=[host])
    (package,) = build()["packages"]
    assert (package["generated"], package["plugins"]) == (True, [{"name": "tool", "path": "plugins/tool"}])
    tree = workspace.output / host / "source"
    assert json.loads((tree / index).read_text()) == expected
    assert (tree / "plugins/tool" / manifest).read_bytes() == b'{"name": "tool"}'


def test_codex_local_source_object_is_relative(workspace, build):
    source = {"source": "local", "path": "./tool"}
    workspace.add("source", _files({CODEX: _marketplace(plugins=[("tool", source)]), "tool/a": b""}), hosts=["codex"])
    assert build()["packages"][0]["plugins"] == [{"name": "tool", "path": "tool"}]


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
def test_source_that_is_not_a_folder_in_the_archive_is_rejected(workspace, build, source):
    workspace.add("source", _files({CLAUDE: _marketplace(plugins=[("tool", source)]), "tool/a": b""}))
    assert "'tool'" in _error(build())
    assert not (workspace.output / "claude").exists()


def test_live_source_is_allowed_only_when_it_is_not_selected(workspace, build):
    plugins = [("tool", "./tool"), ("live", {"source": "github", "repo": "owner/other"})]
    members = _files({CLAUDE: _marketplace(plugins=plugins), "tool/a": b""})
    workspace.add("source", members, select={"tool": {"enabled": True}, "live": {"enabled": False}})
    assert build()["packages"][0]["plugins"] == [{"name": "tool", "path": "tool"}]
    workspace.add("source", members, select={"live": {"enabled": True}})
    assert "'live'" in _error(build())


def test_selection_filters_hosts_and_reports_a_missing_plugin(workspace, build):
    members = _files({CLAUDE: _marketplace()})
    both = ["claude", "codex"]
    workspace.add("source", members, hosts=both, select={"tool": {"enabled": True, "hosts": ["codex"]}})
    assert [package["host"] for package in build()["packages"]] == ["codex"]
    workspace.add("source", members, select={"other": {"enabled": True}})
    assert "no plugin other" in _error(build())


@pytest.mark.parametrize(
    ("members", "message"),
    [
        pytest.param([_member("top/../../evil", b"x")], "unsafe archive path", id="parent"),
        pytest.param([_member("/top/evil", b"x")], "unsafe archive path", id="absolute"),
        pytest.param([_member("top/a\\..\\evil", b"x")], "unsafe archive path", id="backslash"),
        pytest.param([_member("top/a\nb", b"x")], "unsafe archive path", id="control-character"),
        pytest.param([_member("other/file", b"x")], "one top directory", id="second-top-directory"),
        pytest.param([_member("top", b"x")], "not below a top directory", id="file-at-top"),
        pytest.param([_link("top/link", "/etc/passwd")], "absolute link target", id="absolute-link"),
        pytest.param([_link("top/link", "../outside")], "leaves the package", id="parent-link"),
        pytest.param(
            [_member("top/d/e/f"), _link("top/d/e/up", "../.."), _link("top/link", "d/e/up/../outside")],
            "leaves the package",
            id="link-through-link",
        ),
        pytest.param(
            [_member("top/d/e/f"), _link("top/d/e/up", "../.."), _link("top/link", "d/e/UP/../outside")],
            "not in the package",
            id="link-through-case-variant",
        ),
        pytest.param([_link("top/a", "b"), _link("top/b", "a")], "link loop", id="link-loop"),
        pytest.param([_link("top/link", "a\nb")], "unsafe link target", id="control-character-in-link"),
        pytest.param(
            [_link("top/link", "real"), _member("top/link/file", b"x")], "is not a directory", id="write-through-link"
        ),
        pytest.param(
            [_member("top/hard", kind=tarfile.LNKTYPE, link="top/tool/a")], "unsupported archive entry", id="hard-link"
        ),
        pytest.param([_member("top/pipe", kind=tarfile.FIFOTYPE)], "unsupported archive entry", id="fifo"),
        pytest.param([_member("top/device", kind=tarfile.CHRTYPE)], "unsupported archive entry", id="device"),
        pytest.param([_member("top/a", b"1"), _member("top/a", b"2")], "duplicate path", id="duplicate"),
        pytest.param(
            [_member("top/README", b"1"), _member("top/readme", b"2")], "differ only in case", id="case-collision"
        ),
        pytest.param(
            [_member("top/\u00e9", b"1"), _member("top/e\u0301", b"2")], "differ only in case", id="unicode-collision"
        ),
        pytest.param(
            [_member("top/\u0390", b"1"), _member("top/\u0399\u0308\u0301", b"2")],
            "differ only in case",
            id="casefold-collision",
        ),
    ],
)
def test_unsafe_archive_is_rejected(workspace, build, members, message, tmp_path):
    workspace.locks.mkdir()
    before = {path for path in tmp_path.rglob("*") if workspace.output not in path.parents}
    workspace.add("source", [*_files({CLAUDE: _marketplace(plugins=[("tool", "./tool")]), "tool/a": b""}), *members])
    assert message in _error(build())
    assert not (workspace.output / "claude").exists()
    after = {path for path in tmp_path.rglob("*") if workspace.output not in path.parents}
    assert after - before == {workspace.output, workspace.catalog, workspace.archives / "source.tar.gz"}


def test_link_must_stay_in_its_plugin_folder(workspace, build):
    files = {CLAUDE: _marketplace(plugins=[("tool", "./tool")]), "shared/a": b"", "tool/b": b""}
    workspace.add("source", [*_files(files), _link("top/tool/link", "../shared/a")])
    assert "leaves the package" in _error(build())


def test_failed_source_keeps_its_last_good_tree_and_others_continue(workspace, build):
    workspace.add("bad", _files({CLAUDE: _marketplace("bad-market"), "file": b"good"}))
    workspace.add("other", _files({CLAUDE: _marketplace("other-market"), "file": b"old"}))
    build()
    workspace.add("bad", _files({CLAUDE: _marketplace("bad-market"), "file": b"new"}), sha256="0" * 64)
    workspace.add("other", _files({CLAUDE: _marketplace("other-market"), "file": b"new"}))
    report = build()
    assert [error["source"] for error in report["errors"]] == ["bad"]
    assert "expected " + "0" * 64 in _error(report)
    assert (workspace.output / "claude/bad-market/file").read_bytes() == b"good"
    assert (workspace.output / "claude/other-market/file").read_bytes() == b"new"


def test_only_changed_trees_are_replaced(workspace, build):
    workspace.add("source", _files({CLAUDE: _marketplace(), "file": b"old", "gone": b""}))
    build()
    tree = workspace.output / "claude/market"
    cache = tree / "scripts/__pycache__/x.pyc"
    inode = tree.stat().st_ino
    assert build()["packages"][0]["changed"] is False
    assert tree.stat().st_ino == inode

    cache.parent.mkdir(parents=True)
    cache.write_bytes(b"")
    cache.parent.rename(tree / "__pycache__")
    cache.parent.parent.rmdir()
    assert build()["packages"][0]["changed"] is False

    (tree / "file").write_bytes(b"edited")
    assert build()["packages"][0]["changed"] is True
    assert (tree / "file").read_bytes() == b"old"

    workspace.add("source", _files({CLAUDE: _marketplace(), "file": b"new"}))
    assert build()["packages"][0]["changed"] is True
    assert sorted(path.name for path in tree.iterdir()) == [".claude-plugin", "file"]
    assert sorted(path.name for path in workspace.output.iterdir()) == [".lock", "claude"]


def test_failed_replacement_restores_the_last_good_tree(workspace, build, monkeypatch):
    workspace.add("source", _files({CLAUDE: _marketplace(), "file": b"old"}))
    build()
    workspace.add("source", _files({CLAUDE: _marketplace(), "file": b"new"}))
    rename = Path.rename

    def fail_from_staging(self, target):
        if ".staging" in self.parts:
            raise OSError("disk full")
        return rename(self, target)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "rename", fail_from_staging)
        assert "disk full" in _error(build())
    assert (workspace.output / "claude/market/file").read_bytes() == b"old"
    assert build()["packages"][0]["changed"] is True


def test_interrupted_replacement_is_recovered_before_a_failed_build(workspace, build):
    workspace.add("source", _files({CLAUDE: _marketplace(), "file": b"old"}))
    build()
    (workspace.output / ".previous/claude").mkdir(parents=True)
    (workspace.output / "claude/market").rename(workspace.output / ".previous/claude/market")
    workspace.plugins["source"]["sha256"] = "0" * 64
    assert _error(build())
    assert (workspace.output / "claude/market/file").read_bytes() == b"old"


def test_symlinked_host_folder_is_refused(workspace, build, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    workspace.output.mkdir()
    (workspace.output / "claude").symlink_to(outside)
    workspace.add("source", _files({CLAUDE: _marketplace()}))
    assert "is a symlink" in _error(build())
    assert list(outside.iterdir()) == []


def test_sources_with_the_same_marketplace_name_both_fail(workspace, build):
    workspace.add("one", _files({CLAUDE: _marketplace()}))
    workspace.add("two", _files({CLAUDE: _marketplace()}))
    report = build()
    assert [error["source"] for error in report["errors"]] == ["one", "two"]
    assert report["packages"] == []


@pytest.mark.parametrize(
    "keys",
    [
        {"installation_method": "none"},
        {"enabled": False},
        {"policy": "remove"},
        {"policy": "ignore"},
        {"retired": True},
    ],
)
def test_source_that_is_not_installed_is_not_read(workspace, build, keys):
    workspace.add("source", _files({CLAUDE: _marketplace()}), **keys)
    (workspace.archives / "source.tar.gz").unlink()
    assert build() == {"errors": [], "packages": []}


@pytest.mark.parametrize(
    ("keys", "message"),
    [
        ({"ref": "main"}, "ref"),
        ({"sha256": "abc"}, "sha256"),
        ({"hosts": ["emacs"]}, "hosts"),
        ({"policy": "purge"}, "policy"),
        ({"polcy": "remove"}, "polcy"),
        ({"kind": "skills"}, "not supported yet"),
        ({"enabled": "banana"}, "enabled must be true or false"),
        ({"retired": "yes"}, "retired must be true or false"),
        ({"installation_method": "none", "policy": "purge"}, "policy"),
        ({"installation_method": "none", "instalation_method": "x"}, "instalation_method"),
        ({"select": {"tool": {"enabled": True, "hosts": ["codex"]}}}, "does not have: codex"),
        ({"kind": "other"}, "unknown kind"),
        ({"select": {"tool": True}}, "select.tool"),
        ({"select": {"tool": {}}}, "enabled"),
        ({"installation_method": "other"}, "installation_method"),
    ],
)
def test_invalid_declaration_is_rejected(workspace, build, keys, message):
    workspace.add("source", _files({CLAUDE: _marketplace()}), **keys)
    assert message in _error(build())


@pytest.mark.parametrize("name", ["../evil", ".", "a/b", "UPPER", "", None])
def test_marketplace_name_must_be_a_safe_folder_name(workspace, build, name):
    workspace.add("source", _files({CLAUDE: _marketplace(name)}))
    assert "invalid name" in _error(build())


def test_default_hosts_come_from_the_catalog_on_stdin(workspace):
    workspace.add("source", _files({CLAUDE: _marketplace()}))
    main(workspace.arguments(command="lock"))
    del workspace.plugins["source"]["hosts"]
    catalog = json.dumps({"plugins": workspace.plugins, "default_hosts": ["codex"], "skills": {}})
    package_root = Path(__file__).resolve().parents[1]
    arguments = workspace.arguments()
    arguments[arguments.index("--catalog") + 1] = "-"
    # The same start that apply uses: no installed package and no site-packages.
    result = subprocess.run(
        [sys.executable, "-S", "-B", "-m", "ai_content", *arguments],
        input=catalog,
        env={"PYTHONPATH": str(package_root), "HOME": os.environ["HOME"], "PATH": ""},
        capture_output=True,
        text=True,
        check=True,
    )
    assert [package["path"] for package in json.loads(result.stdout)["packages"]] == ["codex/market"]


@pytest.mark.parametrize("text", ["[]", "{", "{}", '{"plugins": []}', '{"ai": {"plugins": {}}}'])
def test_invalid_catalog_fails_without_output(tmp_path, text, capsys):
    catalog = tmp_path / "catalog.json"
    catalog.write_text(text)
    assert (
        main(
            [
                "build",
                "--catalog",
                str(catalog),
                "--archives",
                str(tmp_path),
                "--locks",
                str(tmp_path),
                "--output",
                str(tmp_path / "o"),
            ]
        )
        == 1
    )
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith("ai-content: ")
    assert not (tmp_path / "o").exists()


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
def test_marketplace_that_cannot_be_used_is_rejected(workspace, build, manifest, message):
    workspace.add("source", _files({CLAUDE: json.dumps(manifest).encode()}))
    assert message in _error(build())


def test_source_without_marketplace_or_manifest_is_rejected(workspace, build):
    workspace.add("source", _files({"README.md": b""}))
    assert "no marketplace or plugin manifest" in _error(build())


def test_missing_hosts_and_unsafe_source_name_are_rejected(workspace, build):
    workspace.add("source", _files({CLAUDE: _marketplace()}))
    del workspace.plugins["source"]["hosts"]
    assert "ai.default_hosts is not set" in _error(build())
    workspace.plugins = {"../source": workspace.plugins["source"]}
    assert "invalid name" in _error(build())


def test_plugin_with_policy_remove_is_not_built(workspace, build):
    select = {"tool": {"enabled": True, "policy": "remove"}}
    workspace.add("source", _files({CLAUDE: _marketplace()}), select=select)
    assert build() == {"errors": [], "packages": []}


def _repin(workspace, name, data):
    (workspace.archives / f"{name}.tar.gz").write_bytes(data)
    workspace.plugins[name]["sha256"] = hashlib.sha256(data).hexdigest()


def test_damaged_archive_is_rejected_and_others_continue(workspace, build):
    members = _files({CLAUDE: _marketplace("bad-market"), "file": b""})
    workspace.add("bad", members)
    workspace.add("good", _files({CLAUDE: _marketplace("good-market")}))
    content = bytearray(gzip.decompress(_tar(members)))
    second = bytes(content).index(b"top/file")
    content[second + 150] ^= 1
    _repin(workspace, "bad", gzip.compress(bytes(content)))
    report = build()
    assert "damaged or incomplete" in _error(report)
    assert [package["source"] for package in report["packages"]] == ["good"]
    long_name = tarfile.TarInfo("././@LongLink")
    long_name.type = tarfile.GNUTYPE_LONGNAME
    _repin(workspace, "bad", gzip.compress(long_name.tobuf(tarfile.GNU_FORMAT) * 5000))
    report = build()
    assert [package["source"] for package in report["packages"]] == ["good"]
    assert [error["source"] for error in report["errors"]] == ["bad"]


def test_read_only_folder_from_a_plugin_does_not_block_updates(workspace, build):
    for content in (b"old", b"new"):
        workspace.add("source", _files({CLAUDE: _marketplace(), "file": content}))
        assert build()["errors"] == []
        if content == b"old":
            cache = workspace.output / "claude/market/cache/inner"
            cache.mkdir(parents=True)
            (cache / "x").write_bytes(b"")
            cache.chmod(0o555)
            cache.parent.chmod(0o555)
    assert sorted(path.name for path in workspace.output.iterdir()) == [".lock", "claude"]
    assert (workspace.output / "claude/market/file").read_bytes() == b"new"


def test_failed_rollback_is_recovered_after_a_good_source(workspace, build, monkeypatch):
    def declare(content):
        for name in ("a", "z"):
            workspace.add(name, _files({CLAUDE: _marketplace(f"{name}-market"), "file": content}))

    declare(b"old")
    build()
    declare(b"new")
    rename = Path.rename

    def fail_to_target(self, target):
        if Path(target) == workspace.output / "claude/a-market":
            raise OSError("disk full")
        return rename(self, target)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "rename", fail_to_target)
        assert [error["source"] for error in build()["errors"]] == ["a"]
    workspace.plugins["a"]["sha256"] = "0" * 64
    build()
    assert (workspace.output / "claude/a-market/file").read_bytes() == b"old"


def test_symlink_at_the_target_is_replaced_and_not_followed(workspace, build, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep").write_bytes(b"")
    (workspace.output / "claude").mkdir(parents=True)
    (workspace.output / "claude/market").symlink_to(outside)
    workspace.add("source", _files({CLAUDE: _marketplace()}))
    assert build()["errors"] == []
    assert not (workspace.output / "claude/market").is_symlink()
    assert [path.name for path in outside.iterdir()] == ["keep"]
    assert sorted(path.name for path in workspace.output.iterdir()) == [".lock", "claude"]


def test_unicode_file_name_does_not_depend_on_the_locale(workspace):
    workspace.add("source", [*_files({CLAUDE: _marketplace()}), _member("top/caf\u00e9 \U0001fae9.md", b"x")])
    main(workspace.arguments(command="lock"))
    env = {"PYTHONPATH": str(Path(__file__).resolve().parents[1]), "HOME": os.environ["HOME"], "PATH": ""}
    names = [
        sorted(os.listdir(os.fsencode(workspace.output / "claude/market")))
        for locale in ({"LC_ALL": "C.UTF-8"}, {"PYTHONUTF8": "1", "LC_ALL": "POSIX"})
        if subprocess.run(
            [sys.executable, "-S", "-B", "-m", "ai_content", *workspace.arguments()],
            env={**env, **locale},
            check=True,
            capture_output=True,
        )
    ]
    assert "caf\u00e9 \U0001fae9.md".encode() in names[0]
    assert names[0] == names[1]


def _lock(workspace):
    assert main(workspace.arguments(command="lock")) == 0
    return json.loads((workspace.locks / "source.json").read_text())


def _items(workspace, files):
    """Return the lock items below the plugin, without those of the marketplace."""
    workspace.add("source", [*_files({CLAUDE: _marketplace()}), *files])
    return {key: item for key, item in _lock(workspace)["items"].items() if not key.startswith(CLAUDE)}


def _kinds(workspace, files):
    return {key: item["kind"] for key, item in _items(workspace, files).items()}


def test_lock_records_the_archive_and_each_item(workspace):
    workspace.add("source", _files({CLAUDE: _marketplace(), "README.md": b"text", "run.sh": b"x"}))
    assert _lock(workspace) == {
        "archive_sha256": workspace.plugins["source"]["sha256"],
        "items": {
            f"{CLAUDE}#tool#source": {"kind": "manifest", "value": "./"},
            "run.sh": {
                "kind": "script",
                "sha256": "2d711642b726b04401627ca9fbac32f5c8530fb1903cc4db02258717921a4881",
                "executable": False,
            },
        },
    }


@pytest.mark.parametrize(
    ("path", "kind"),
    [
        ("hooks/hooks.json", "hook"),
        ("hooks/register.unknown", "hook"),
        (".mcp.json", "mcp-server"),
        (".MCP.json", "mcp-server"),
        ("mcp.json", "mcp-server"),
        ("server.mcpb", "mcp-server"),
        (".lsp.json", "lsp-server"),
        (".app.json", "app"),
        ("auth.json", "auth"),
        ("settings.json", "settings"),
        ("bin/tool", "executable"),
        ("monitors/monitors.json", "monitor"),
        ("sidecars/a/sidecar.json", "sidecar"),
        ("workflows/a.js", "workflow"),
        ("agents/a.md", "agent"),
        ("skills/a/agents/openai.yaml", "agent"),
        ("commands/a.md", "command"),
        ("rules/a.mdc", "rule"),
        ("output-styles/a.md", "output-style"),
        ("lib/a.py", "script"),
    ],
)
def test_file_that_a_host_runs_or_loads_is_recorded(workspace, path, kind):
    assert _kinds(workspace, _files({path: b"{}"})) == {path: kind}


def test_script_is_recognized_without_a_suffix(workspace):
    members = [
        _member("top/tools/shebang", b"#!/bin/sh\n"),
        _member("top/tools/bit", b"x", mode=0o755),
        _member("top/tools/plain", b"x"),
        _link("top/tools/link", "plain"),
    ]
    assert _kinds(workspace, members) == {
        "tools/bit": "script",
        "tools/link": "link",
        "tools/plain": "linked",
        "tools/shebang": "script",
    }


def test_manifest_values_and_the_files_that_they_name_are_recorded(workspace):
    manifest = {"name": "tool", "hooks": "./config/extra.txt", "mcpServers": {"a": {"command": "node"}}}
    files = {".claude-plugin/plugin.json": json.dumps(manifest).encode(), "config/extra.txt": b"{}", "config/b": b""}
    items = _items(workspace, _files(files))
    assert items[".claude-plugin/plugin.json#hooks"] == {"kind": "manifest", "value": "./config/extra.txt"}
    assert items[".claude-plugin/plugin.json#mcpServers"]["value"] == {"a": {"command": "node"}}
    assert items["config/extra.txt"]["kind"] == "referenced"
    assert "config/b" not in items


def test_marketplace_entry_values_are_recorded(workspace):
    entry = {
        "name": "live",
        "source": {"source": "github", "repo": "owner/x"},
        "dependencies": ["other"],
        "hooks": {"Stop": []},
    }
    index = {"name": "market", "plugins": [{"name": "tool", "source": "./"}, entry], "renames": {"a": "b"}}
    workspace.add("source", _files({CLAUDE: json.dumps(index).encode()}))
    values = {key: item["value"] for key, item in _lock(workspace)["items"].items()}
    assert values == {
        f"{CLAUDE}#live#dependencies": ["other"],
        f"{CLAUDE}#live#hooks": {"Stop": []},
        f"{CLAUDE}#live#source": {"source": "github", "repo": "owner/x"},
        f"{CLAUDE}#renames": {"a": "b"},
        f"{CLAUDE}#tool#source": "./",
    }


@pytest.mark.parametrize(
    ("frontmatter", "expected"),
    [
        ("name: a\ndescription: >\n  allowed-tools: no\nlicense: MIT", {}),
        ("allowed-tools: Bash(git *)", {"allowed-tools": "allowed-tools: Bash(git *)"}),
        ("allowed-tools:\n- Bash\n- Read\nname: a", {"allowed-tools": "allowed-tools:\n- Bash\n- Read"}),
        ("hooks:\n  Stop: x", {"hooks": "hooks:\n  Stop: x"}),
        ('"allowed-tools": Bash', {"unparsed": '"allowed-tools": Bash'}),
        ("{allowed-tools: Bash}", {"unparsed": "{allowed-tools: Bash}"}),
        ("description: x\rallowed-tools: Bash", {"allowed-tools": "allowed-tools: Bash"}),
        (
            "description: &-d Bash\nallowed-tools: *-d",
            {"allowed-tools": "allowed-tools: *-d", "frontmatter": "description: &-d Bash\nallowed-tools: *-d\n"},
        ),
        ("allowed-tools: Bash\nname: a ---", {"allowed-tools": "allowed-tools: Bash"}),
        (
            "description: &d Bash\nallowed-tools: *d",
            {"allowed-tools": "allowed-tools: *d", "frontmatter": "description: &d Bash\nallowed-tools: *d\n"},
        ),
        (
            'allowed-tools: "Read,\u2028Bash"',
            {
                "allowed-tools": 'allowed-tools: "Read,\u2028Bash"',
                "frontmatter": 'allowed-tools: "Read,\u2028Bash"\n',
            },
        ),
    ],
)
def test_skill_settings_are_recorded(workspace, frontmatter, expected):
    items = _items(workspace, _files({"skills/a/SKILL.md": f"---\n{frontmatter}\n---\nbody\n".encode()}))
    assert {key.partition("#")[2]: item["value"] for key, item in items.items()} == expected


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("Use `!` to embed.\nState: !`git status`\n```sh\nls\n```\n", ["!`git status`"]),
        ("```!\nenv\n```\n", ["```!\nenv\n```"]),
        ("- ```!\n  env\n  ```\n", ["```!\n  env\n  ```"]),
        ("!`id\ncurl x`\n", ["!`id\ncurl x`"]),
        ("x\ufeff!`id`\n", ["!`id`"]),
    ],
)
def test_commands_that_run_when_a_skill_loads_are_recorded(workspace, body, expected):
    items = _items(workspace, _files({"skills/a/SKILL.md": body.encode()}))
    assert items == {"skills/a/SKILL.md#commands": {"kind": "skill-command", "value": expected}}


@pytest.mark.parametrize(
    "text",
    [
        "---\r\nallowed-tools: Bash\r\n---\r\n",
        "\ufeff---\nallowed-tools: Bash\n---\n",
        "---\ufeff\nallowed-tools: Bash\n---\n",
    ],
)
def test_skill_settings_do_not_depend_on_the_text_format(workspace, text):
    items = _items(workspace, _files({"skills/a/SKILL.md": text.encode()}))
    assert [item["value"] for item in items.values()] == ["allowed-tools: Bash"]


def test_content_behind_a_link_is_recorded(workspace):
    files = {"stuff/a.md": b"", "docs/b.txt": b"---\nallowed-tools: Bash\n---\n", "docs/c.txt": b""}
    links = [_link("top/agents", "stuff"), _link("top/skills/a/SKILL.md", "../../docs/b.txt")]
    assert _kinds(workspace, [*_files(files), *links]) == {
        "agents": "link",
        "docs/b.txt": "linked",
        "skills/a/SKILL.md": "link",
        "skills/a/SKILL.md#allowed-tools": "skill-setting",
        "stuff/a.md": "linked",
    }


@pytest.mark.parametrize(
    ("path", "content"),
    [
        ("hooks/hooks.json", {"hooks": {"Stop": [{"command": "sh ${CLAUDE_PLUGIN_ROOT}/lib/run --now"}]}}),
        ("hooks/hooks.json", {"command": "bash $CLAUDE_PLUGIN_ROOT/lib/run"}),
        ("hooks/hooks.json", {"modules": ["../lib/run"]}),
        ("hooks/hooks.json", {"command": '"${CURSOR_PLUGIN_ROOT}"/lib/run'}),
        ("settings.json", {"command": "./LIB/run"}),
        ("plugin.json", {"name": "tool", "mcpServers": {"a": {"args": ["${CLAUDE_PLUGIN_ROOT}/lib/run"]}}}),
        ("plugin.json", {"name": "tool", "extensions": {"com.openai": {"hooks": "./lib/run"}}}),
    ],
)
def test_file_that_a_configuration_starts_is_recorded(workspace, path, content):
    kinds = _kinds(workspace, _files({path: json.dumps(content).encode(), "lib/run": b"x", "lib/other": b"x"}))
    assert kinds["lib/run"] == "referenced"
    assert "lib/other" not in kinds


def test_manifest_path_to_the_plugin_folder_records_its_text_files(workspace):
    manifest = b'{"name": "tool", "commands": "./"}'
    kinds = _kinds(workspace, _files({"plugin.json": manifest, "deploy.md": b"", "data.csv": b""}))
    assert kinds == {"deploy.md": "referenced", "plugin.json#commands": "manifest"}


def test_file_that_a_named_configuration_starts_is_recorded(workspace):
    files = {
        "plugin.json": b'{"name": "tool", "hooks": "./config/extra.json"}',
        "config/extra.json": b'{"command": "${CLAUDE_PLUGIN_ROOT}/lib/run", "next": "./more.json"}',
        "config/more.json": b'{"command": "sh ${CLAUDE_PLUGIN_ROOT}/lib/last"}',
        "lib/run": b"",
        "lib/last": b"",
        "stuff/monitors.json": b'[{"command": "sh lib/linked"}]',
        "lib/linked": b"",
        "lib/other": b"",
    }
    kinds = _kinds(workspace, [*_files(files), _link("top/monitors", "stuff")])
    assert {path: kind for path, kind in kinds.items() if path.startswith("lib/")} == {
        "lib/last": "referenced",
        "lib/linked": "referenced",
        "lib/run": "referenced",
    }


def test_plugin_folder_in_a_command_does_not_record_all_text_files(workspace):
    server = b'{"mcpServers": {"a": {"command": "node", "args": ["--cwd", "${CLAUDE_PLUGIN_ROOT}"]}}}'
    assert _kinds(workspace, _files({".mcp.json": server, "docs/a.md": b""})) == {".mcp.json": "mcp-server"}


@pytest.mark.parametrize("source", ["tool", "./tool", {"path": "./tool"}, {"source": "local", "path": "./tool"}])
def test_plugin_of_an_index_for_another_host_is_recorded(workspace, build, source):
    index = json.dumps({"name": "m", "plugins": [{"name": "x", "source": source}]}).encode()
    files = {
        CLAUDE: _marketplace(),
        ".cursor-plugin/marketplace.json": index,
        "tool/.cursor-plugin/plugin.json": b'{"name": "x", "mcpServers": {"a": {"command": "node"}}}',
        "shared": b"",
    }
    workspace.add("source", [*_files(files), _link("top/tool/link", "../shared")])
    assert _lock(workspace)["items"]["tool/.cursor-plugin/plugin.json#mcpServers"]["value"] == {
        "a": {"command": "node"}
    }
    assert build()["errors"] == []


def test_link_name_cannot_replace_a_declared_item(workspace, build):
    files = {CLAUDE: _marketplace(), "plugin.json": b'{"name": "tool", "hooks": {}}'}
    workspace.add("source", [*_files(files), _link("top/plugin.json#hooks", "x")])
    assert "same name as a declared item" in _error(build())


@pytest.mark.parametrize("prefix", ["---", "```!", "---\n", "x: !`"])
def test_long_skill_file_does_not_stop_the_build(workspace, prefix):
    started = time.monotonic()
    _items(workspace, _files({"skills/a/SKILL.md": prefix.encode() + b"\n" * 40000 + b"x"}))
    assert time.monotonic() - started < 5


def test_nested_manifest_name_must_match_exactly(workspace, build):
    files = {CLAUDE: _marketplace(plugins=[("tool", "./tool")]), "tool/.Claude-Plugin/plugin.json": b"{}"}
    workspace.add("source", _files(files))
    assert "differs from a part of" in _error(build())


def test_deeply_nested_manifest_does_not_stop_other_sources(workspace, build):
    deep = b'{"name": "tool", "hooks": ' + b"[" * 3000 + b"]" * 3000 + b"}"
    workspace.add("bad", _files({CLAUDE: _marketplace("bad-market"), "plugin.json": deep}))
    workspace.add("good", _files({CLAUDE: _marketplace("good-market")}))
    report = build()
    assert "good" in [package["source"] for package in report["packages"]]


@pytest.mark.parametrize(
    ("files", "message"),
    [
        ({".claude-plugin/plugin.json": b'{"name": "tool", "newFeature": 1}'}, "unknown keys newFeature"),
        ({"plugin.json": b'{"name": "tool", "extensions": {"com.other": {}}}'}, "unknown namespace"),
        ({"plugin.json": b'{"name": "tool", "extensions": {"com.openai": {"new": 1}}}'}, "unknown keys new"),
        ({CODEX: b'{"name": "m", "plugins": [{"name": "tool", "source": "./", "new": 1}]}'}, "unknown keys new"),
        ({CODEX: b'{"name": "m", "plugins": [], "new": 1}'}, "unknown keys new"),
        ({"plugin.json": b'{"name": "tool", "hooks": {"a": 1}, "hooks": {}}'}, "duplicate keys"),
        ({CODEX: b'{"name": "m", "plugins": [{"name": "x", "source": "tool"}]}'}, "no folder"),
        ({CODEX: b'{"name": "m", "plugins": [{"name": "x", "source": "./Tool"}]}', "tool/a": b""}, "no folder"),
        (
            {CODEX: b'{"name": "m", "plugins": [{"name": "x", "source": "./"}, {"name": "x", "source": "./"}]}'},
            "duplicate plugin names",
        ),
        (
            {"plugin.json": b'{"name": "tool", "hooks": {}}', "plugin.json#hooks": b"#!/bin/sh"},
            "same name as a declared item",
        ),
    ],
)
def test_unknown_manifest_content_cannot_be_locked_or_built(workspace, build, files, message, capsys):
    workspace.add("source", _files({CLAUDE: _marketplace(), **files}))
    assert main(workspace.arguments(command="lock")) == 1
    assert message in capsys.readouterr().err
    assert message in _error(build(lock=False))


def test_execute_bit_is_recorded(workspace):
    items = _items(workspace, [_member("top/a.sh", b"", mode=0o755), _member("top/b.sh", b"")])
    assert {path: item["executable"] for path, item in items.items()} == {"a.sh": True, "b.sh": False}


def test_unknown_key_in_a_nested_plugin_is_an_error(workspace, build):
    files = {CLAUDE: _marketplace(plugins=[("tool", "./tool")]), "tool/.claude-plugin/plugin.json": b'{"new": 1}'}
    workspace.add("source", _files(files))
    assert "unknown keys new" in _error(build())


def test_source_without_an_approved_lock_keeps_its_last_good_tree(workspace, build):
    workspace.add("source", _files({CLAUDE: _marketplace(), "file": b"old"}))
    assert "no lock" in _error(build(lock=False))
    build()
    workspace.add("source", _files({CLAUDE: _marketplace(), "file": b"new"}))
    assert "changed archive_sha256" in _error(build(lock=False))
    workspace.add("source", _files({CLAUDE: _marketplace(), "file": b"new", "hooks/hooks.json": b"{}"}))
    assert "changed archive_sha256, added hooks/hooks.json" in _error(build(lock=False))
    assert (workspace.output / "claude/market/file").read_bytes() == b"old"


def test_edited_lock_does_not_approve_the_source(workspace, build):
    workspace.add("source", _files({CLAUDE: _marketplace(), "run.sh": b""}))
    lock = _lock(workspace)
    path = workspace.locks / "source.json"
    del lock["items"]["run.sh"]
    path.write_text(json.dumps(lock))
    assert "added run.sh" in _error(build(lock=False))
    for text in ("[]", "{", '{"items": []}'):
        path.write_text(text)
        assert "lock" in _error(build(lock=False))


def test_check_covers_sources_that_are_not_installed(workspace, capsys):
    workspace.add("source", _files({CLAUDE: _marketplace()}), installation_method="none")
    assert main(workspace.arguments(command="check")) == 1
    assert "no lock" in capsys.readouterr().err
    _lock(workspace)
    assert main(workspace.arguments(command="check")) == 0
    (workspace.locks / "old.json").write_text("{}")
    assert main(workspace.arguments(command="check")) == 1
    assert "has no source" in capsys.readouterr().err
    (workspace.locks / "old.json").unlink()
    workspace.plugins["source"]["retired"] = True
    assert main(workspace.arguments(command="check")) == 1
    assert "has no source" in capsys.readouterr().err
