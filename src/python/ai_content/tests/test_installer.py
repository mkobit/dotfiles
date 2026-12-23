"""Test ``apply``, ``plan``, and ``verify`` with fake host commands and a temporary HOME."""

import hashlib
import io
import json
import os
import pwd
import re
import shutil
import sys
import tarfile
from pathlib import Path
from typing import Any, Dict

import pytest

from ai_content.__main__ import main

HOSTS = ("antigravity", "claude", "codex", "cursor")
FAKE = Path(__file__).with_name("fake_host.py")


class Machine:
    catalog: Dict[str, Any]

    def __init__(self, root):
        self.root, self.home = root, root / "home"
        self.authored, self.archives, self.locks = root / "authored", root / "archives", root / "locks"
        self.output, self.bin = self.home / ".local/share/ai", root / "bin"
        for folder in (self.home, self.archives, self.locks, self.bin):
            folder.mkdir()
        for name in ("claude", "codex", "agy"):
            self.command(name)
        self.catalog = {
            "default_hosts": list(HOSTS),
            "marketplaces": {"market": {"authored": True}},
            "authored_plugins": {},
            "plugins": {},
        }
        self.write("tool", {"skills/a/SKILL.md": "one"})

    def command(self, name):
        path = self.bin / name
        path.write_text(f'#!/bin/sh\nexec "{sys.executable}" -I -S -B "{FAKE}" {name} "$@"\n')
        path.chmod(0o755)

    def write(self, plugin, files, marketplace="market"):
        for path, content in files.items():
            file = self.authored / marketplace / plugin / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(content)

    def add_upstream(self, name, marketplace, plugins=("up",)):
        index = {"name": marketplace, "plugins": [{"name": plugin, "source": f"./{plugin}"} for plugin in plugins]}
        files = {".claude-plugin/marketplace.json": json.dumps(index)}
        files.update({f"{plugin}/.claude-plugin/plugin.json": json.dumps({"name": plugin}) for plugin in plugins})
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
            for path, content in files.items():
                info = tarfile.TarInfo(f"top/{path}")
                info.size = len(content)
                archive.addfile(info, io.BytesIO(content.encode()))
        data = buffer.getvalue()
        (self.archives / f"{name}.tar.gz").write_bytes(data)
        self.catalog["plugins"][name] = {
            "installation_method": "chezmoi_external",
            "repo": "owner/repo",
            "ref": "a" * 40,
            "sha256": hashlib.sha256(data).hexdigest(),
            "hosts": ["claude"],
        }
        self.run("lock")

    def run(self, command, *extra):
        catalog = self.root / "catalog.json"
        catalog.write_text(json.dumps(self.catalog))
        paths = {"--home": self.home, "--output": self.output}
        if command != "verify":
            paths.update({"--catalog": catalog, "--archives": self.archives, "--locks": self.locks})
        if command == "lock":
            del paths["--home"], paths["--output"]
        elif command != "verify":
            paths["--authored"] = self.authored
        return main([command, *(str(item) for pair in paths.items() for item in pair), *extra])

    def state(self, host):
        path = self.home / f"{host}.json"
        return json.loads(path.read_text()) if path.exists() else {"marketplaces": {}, "plugins": {}}

    def edit(self, host, change):
        state = self.state(host)
        change(state)
        (self.home / f"{host}.json").write_text(json.dumps(state))
        if host == "claude":
            installed = {name: [{"scope": "user"}] for name in state["plugins"]}
            (self.home / ".claude/plugins").mkdir(parents=True, exist_ok=True)
            (self.home / ".claude/plugins/installed_plugins.json").write_text(json.dumps({"plugins": installed}))
            file = self.home / ".claude/plugins/known_marketplaces.json"
            known = json.loads(file.read_text()) if file.exists() else {}
            file.write_text(json.dumps({name: item for name, item in known.items() if name in state["marketplaces"]}))

    def add_by_hand(self, host, marketplace="hand", plugin="mine"):
        def change(state):
            state["marketplaces"][marketplace] = {"path": None}
            state["plugins"][f"{plugin}@{marketplace}"] = {"enabled": True, "version": "1"}

        self.edit(host, change)

    def calls(self):
        """Return the changes since the last call."""
        path = self.home / "calls"
        lines = path.read_text().splitlines() if path.exists() else []
        path.write_text("")
        return lines

    def fail(self, *lines):
        (self.home / "fail").write_text("\n".join(lines))

    def records(self):
        value = json.loads((self.home / ".local/state/dotfiles/ai-content.json").read_text())
        return {(item["host"], item["marketplace"], item["plugin"]) for item in value["items"]}


@pytest.fixture
def machine(tmp_path, monkeypatch):
    machine = Machine(tmp_path)
    monkeypatch.setenv("HOME", str(machine.home))
    monkeypatch.setenv("PATH", f"{machine.bin}{os.pathsep}/usr/bin{os.pathsep}/bin")
    for name in ("CLAUDE_CONFIG_DIR", "CODEX_HOME"):
        monkeypatch.delenv(name, raising=False)
    real = Path(pwd.getpwuid(os.getuid()).pw_dir).resolve()
    assert Path.home().resolve() != real
    for name in ("claude", "codex", "agy"):
        assert shutil.which(name) == str(machine.bin / name)
    return machine


def _tree(root):
    return {
        path.relative_to(root).as_posix(): os.readlink(path) if path.is_symlink() else path.read_bytes()
        for path in root.rglob("*")
        if path.is_symlink() or path.is_file()
    }


def test_new_machine_gets_each_plugin_and_a_second_apply_changes_nothing(machine, capsys):
    assert machine.run("apply") == 0
    output = machine.output
    assert machine.calls() == [
        f"agy install {output}/antigravity/market/plugins/tool",
        f"claude marketplace add {output}/claude/market",
        "claude install tool@market --scope user",
        f"codex marketplace add {output}/codex/market",
        "codex add tool@market",
    ]
    skill = "skills/a/SKILL.md"
    assert (machine.home / ".gemini/config/plugins/tool" / skill).read_text() == "one"
    assert (machine.home / ".cursor/plugins/local/tool" / skill).read_text() == "one"
    assert machine.records() == {
        ("antigravity", "market", "tool"),
        ("claude", "market", ""),
        ("claude", "market", "tool"),
        ("codex", "market", ""),
        ("codex", "market", "tool"),
        ("cursor", "market", "tool"),
    }
    capsys.readouterr()
    before = _tree(machine.home)
    assert machine.run("apply") == 0
    assert machine.calls() == []
    assert capsys.readouterr().out == ""
    after = _tree(machine.home)
    assert {path for path in before if before[path] != after.get(path)} <= {"calls"}
    assert machine.run("verify") == 0


def test_plan_lists_each_change_and_writes_nothing(machine, capsys):
    machine.add_by_hand("claude")
    machine.add_by_hand("codex")
    before = _tree(machine.root)
    assert machine.run("plan") == 0
    lines = capsys.readouterr().out.splitlines()
    for line in (
        f"claude plugin marketplace add {machine.output}/claude/market",
        "claude plugin install tool@market --scope user",
        "claude plugin uninstall mine@hand --scope user",
        "claude plugin marketplace remove hand",
        "codex plugin remove mine@hand",
        "codex plugin marketplace remove hand",
        f"copy tool to {machine.home}/.cursor/plugins/local/tool",
    ):
        assert line in lines
    after = _tree(machine.root)
    del after["catalog.json"]
    assert after == before
    assert not machine.output.exists()
    assert machine.calls() == []
    assert not (machine.home / ".local/state").exists()


def test_changed_content_updates_each_copy(machine, capsys):
    machine.run("apply")
    machine.calls()
    machine.write("tool", {"skills/a/SKILL.md": "two"})
    capsys.readouterr()
    assert machine.run("plan") == 0
    assert "claude reads new content of tool@market in place" in capsys.readouterr().out
    assert machine.run("apply") == 0
    assert machine.calls() == [
        f"agy install {machine.output}/antigravity/market/plugins/tool",
        "codex add tool@market",
    ]
    for copy in (".gemini/config/plugins/tool", ".cursor/plugins/local/tool"):
        assert (machine.home / copy / "skills/a/SKILL.md").read_text() == "two"
    assert machine.run("verify") == 0
    machine.run("apply")
    assert machine.calls() == []


@pytest.mark.parametrize("host", ["claude", "codex"])
def test_undeclared_marketplace_and_plugin_are_removed(machine, host):
    machine.run("apply")
    machine.add_by_hand(host)
    machine.calls()
    assert machine.run("apply") == 0
    assert list(machine.state(host)["marketplaces"]) == ["market"]
    assert list(machine.state(host)["plugins"]) == ["tool@market"]


@pytest.mark.parametrize("host", ["claude", "codex"])
def test_ignored_marketplace_and_its_plugins_stay(machine, capsys, host):
    machine.add_by_hand(host)
    machine.catalog["marketplaces"]["hand"] = {"policy": "ignore"}
    assert machine.run("apply") == 0
    assert "hand" in machine.state(host)["marketplaces"]
    assert "mine@hand" in machine.state(host)["plugins"]
    assert "hand" not in capsys.readouterr().err


def test_removed_plugin_leaves_each_host_but_its_marketplace_stays(machine):
    machine.write("other", {"a": ""})
    machine.run("apply")
    shutil.rmtree(machine.authored / "market/other")
    machine.calls()
    assert machine.run("apply") == 0
    for host in ("claude", "codex"):
        assert list(machine.state(host)["plugins"]) == ["tool@market"]
        assert list(machine.state(host)["marketplaces"]) == ["market"]
    assert list(machine.state("agy")["plugins"]) == ["tool"]
    assert not (machine.home / ".cursor/plugins/local/other").exists()
    assert not [record for record in machine.records() if record[2] == "other"]


@pytest.mark.parametrize("how", ["policy", "undeclared"])
def test_removed_marketplace_leaves_each_host_and_its_trees_are_deleted(machine, how):
    machine.write("other", {"a": ""}, marketplace="second")
    machine.catalog["marketplaces"]["second"] = {"authored": True}
    machine.run("apply")
    assert (machine.output / "claude/second").is_dir()
    if how == "policy":
        machine.catalog["marketplaces"]["second"]["policy"] = "remove"
    else:
        shutil.rmtree(machine.authored / "second")
        del machine.catalog["marketplaces"]["second"]
    machine.calls()
    assert machine.run("apply") == 0
    calls = machine.calls()
    assert calls.index("claude uninstall other@second --scope user") < calls.index("claude marketplace remove second")
    for host in HOSTS:
        assert [path.name for path in (machine.output / host).iterdir()] == ["market"]
    assert not [record for record in machine.records() if record[1] == "second"]
    machine.run("apply")
    assert machine.calls() == []


def test_renamed_marketplace_is_replaced_in_one_run(machine):
    machine.run("apply")
    machine.authored.joinpath("market").rename(machine.authored / "renamed")
    machine.catalog["marketplaces"] = {"renamed": {"authored": True}}
    assert machine.run("apply") == 0
    for host in ("claude", "codex"):
        assert list(machine.state(host)["plugins"]) == ["tool@renamed"]
        assert list(machine.state(host)["marketplaces"]) == ["renamed"]
    assert (machine.home / ".cursor/plugins/local/tool").is_dir()
    assert list(machine.state("agy")["plugins"]) == ["tool"]
    assert {record[1] for record in machine.records()} == {"renamed"}
    assert machine.run("verify") == 0


def test_empty_catalog_removes_nothing(machine):
    machine.run("apply")
    machine.add_by_hand("claude")
    machine.calls()
    shutil.rmtree(machine.authored / "market")
    machine.catalog = {"plugins": {}}
    records = machine.records()
    assert machine.run("apply") == 0
    assert machine.calls() == []
    assert machine.records() == records
    assert (machine.output / "claude/market").is_dir()


@pytest.mark.parametrize("listing", ["claude list", "claude marketplace list"])
def test_unreadable_list_changes_nothing_on_that_host_only(machine, capsys, listing):
    machine.add_by_hand("claude")
    machine.add_by_hand("codex")
    before = machine.state("claude")
    machine.fail(listing)
    assert machine.run("apply") == 1
    assert machine.state("claude") == before
    assert list(machine.state("codex")["plugins"]) == ["tool@market"]
    assert "claude: claude plugin" in capsys.readouterr().err


def test_list_with_an_unknown_shape_changes_nothing(machine):
    (machine.bin / "claude").write_text("#!/bin/sh\necho '{}'\n")
    machine.add_by_hand("claude")
    assert machine.run("apply") == 1
    assert "mine@hand" in machine.state("claude")["plugins"]


def test_missing_command_keeps_the_records_and_the_trees(machine, capsys):
    machine.run("apply")
    records = machine.records()
    (machine.bin / "claude").unlink()
    shutil.rmtree(machine.authored / "market")
    del machine.catalog["marketplaces"]["market"]
    machine.catalog["marketplaces"]["other"] = {"policy": "ignore"}
    assert machine.run("apply") == 0
    assert "claude: the command is not installed" in capsys.readouterr().err
    assert machine.records() == {record for record in records if record[0] == "claude"}
    assert (machine.output / "claude/market").is_dir()
    assert not (machine.output / "codex/market").exists()


def test_one_failure_does_not_stop_the_other_items(machine, capsys):
    machine.write("other", {"a": ""})
    machine.fail("claude install other")
    assert machine.run("apply") == 1
    assert "claude: other@market" in capsys.readouterr().err
    assert list(machine.state("claude")["plugins"]) == ["tool@market"]
    assert set(machine.state("codex")["plugins"]) == {"other@market", "tool@market"}
    assert ("claude", "market", "other") not in machine.records()
    machine.fail()
    machine.calls()
    assert machine.run("apply") == 0
    assert machine.calls() == ["claude install other@market --scope user"]


def test_source_that_does_not_build_keeps_what_is_installed(machine, capsys):
    machine.run("apply")
    machine.add_by_hand("claude")
    machine.catalog["authored_plugins"]["market"] = {"tool": {"unknown": True}}
    machine.calls()
    assert machine.run("apply") == 1
    assert machine.calls() == []
    assert "mine@hand is not declared. It stays until each source builds" in capsys.readouterr().err
    assert len(machine.records()) == 6


@pytest.mark.parametrize("host", ["claude", "codex", "agy"])
def test_plugin_that_you_disabled_stays_disabled(machine, capsys, host):
    machine.run("apply")
    name = "tool" if host == "agy" else "tool@market"
    machine.edit(host, lambda state: state["plugins"][name].update(enabled=False))
    machine.write("tool", {"skills/a/SKILL.md": "two"})
    assert machine.run("apply") == 0
    assert machine.state(host)["plugins"][name]["enabled"] is False
    assert machine.run("verify") == 0
    machine.edit(host, lambda state: state["plugins"][name].update(enabled=True))
    assert machine.run("apply") == 0
    assert machine.run("verify") == 0
    copies = {
        "codex": next((machine.home / ".codex/plugins/cache/market/tool").iterdir()),
        "agy": machine.home / ".gemini/config/plugins/tool",
        "claude": machine.output / "claude/market/plugins/tool",
    }
    assert (copies[host] / "skills/a/SKILL.md").read_text() == "two"


def test_claude_marketplace_moves_without_a_removal(machine):
    machine.run("apply")
    old, machine.output = machine.output, machine.home / "moved"
    machine.calls()
    assert machine.run("apply") == 0
    calls = [call for call in machine.calls() if call.startswith("claude")]
    assert calls == [f"claude marketplace add {machine.output}/claude/market"]
    assert old.is_dir()


def test_codex_marketplace_moves_and_keeps_a_disabled_plugin(machine):
    machine.run("apply")
    machine.edit("codex", lambda state: state["plugins"]["tool@market"].update(enabled=False))
    machine.output = machine.home / "moved"
    assert machine.run("apply") == 0
    assert machine.state("codex")["marketplaces"]["market"]["path"] == f"{machine.output}/codex/market"
    assert machine.state("codex")["plugins"]["tool@market"]["enabled"] is False


def test_codex_marketplace_without_a_folder_is_repaired(machine):
    machine.run("apply")
    machine.edit("codex", lambda state: state["marketplaces"]["market"].update(path="/absent"))
    assert machine.run("apply") == 0
    assert machine.state("codex")["marketplaces"]["market"]["path"] == f"{machine.output}/codex/market"


def test_dependency_of_a_declared_plugin_stays(machine, capsys):
    manifest = {"name": "tool", "version": "1", "dependencies": ["helper"]}
    machine.write("tool", {".claude-plugin/plugin.json": json.dumps(manifest)})
    machine.edit("claude", lambda state: state["plugins"].update({"helper@market": {}, "extra@market": {}}))
    assert machine.run("apply") == 0
    assert set(machine.state("claude")["plugins"]) == {"helper@market", "tool@market"}


def test_project_plugin_and_its_marketplace_stay(machine):
    machine.add_by_hand("claude")
    machine.edit("claude", lambda state: state["plugins"]["mine@hand"].update(scope="project"))
    assert machine.run("apply") == 0
    assert "mine@hand" in machine.state("claude")["plugins"]


@pytest.mark.parametrize(
    ("folder", "host"), [(".cursor/plugins/local/tool", "cursor"), (".gemini/config/plugins/tool", "antigravity")]
)
def test_folder_that_is_not_managed_stays(machine, capsys, folder, host):
    (machine.home / folder).mkdir(parents=True)
    (machine.home / folder / "mine").write_text("mine")
    if host == "antigravity":
        machine.edit("agy", lambda state: state["plugins"].update(tool={}))
    assert machine.run("apply") == 0
    assert [path.name for path in (machine.home / folder).iterdir()] == ["mine"]
    assert f"{host}: tool is not managed" in capsys.readouterr().err
    assert (host, "market", "tool") not in machine.records()


@pytest.mark.parametrize("folder", [".cursor/plugins/local/tool", ".gemini/config/plugins/tool"])
def test_copy_that_you_changed_is_replaced_and_reported(machine, capsys, folder):
    machine.run("apply")
    file = machine.home / folder / "skills/a/SKILL.md"
    file.write_text("mine")
    assert machine.run("verify") == 1
    assert "the installed copy changed after the last apply" in capsys.readouterr().err
    assert machine.run("apply") == 0
    assert file.read_text() == "one"
    assert "tool@market was changed after the installation, and is replaced" in capsys.readouterr().err


@pytest.mark.parametrize("folder", [".cursor", ".cursor/plugins/local", ".local/state/dotfiles"])
def test_symlink_on_the_way_to_a_target_is_refused(machine, capsys, folder):
    outside = machine.root / "outside"
    outside.mkdir()
    path = machine.home / folder
    path.parent.mkdir(parents=True, exist_ok=True)
    path.symlink_to(outside)
    assert machine.run("apply") == 1
    assert "refusing symlink" in capsys.readouterr().err
    assert list(outside.iterdir()) == []


@pytest.mark.parametrize("text", ["", "{}", '{"version": 2, "items": [], "trees": {}}', '{"version": 1, "items": [1]}'])
def test_damaged_state_stops_the_run(machine, text):
    machine.run("apply")
    (machine.home / ".local/state/dotfiles/ai-content.json").write_text(text)
    machine.calls()
    assert machine.run("apply") == 1
    assert machine.calls() == []


def test_skipped_host_keeps_its_records(machine):
    machine.run("apply")
    machine.calls()
    machine.write("tool", {"skills/a/SKILL.md": "two"})
    assert machine.run("apply", "--skip-host", "antigravity") == 0
    assert not [call for call in machine.calls() if call.startswith("agy")]
    assert ("antigravity", "market", "tool") in machine.records()


def test_downloaded_marketplace_is_registered_and_updated_only_with_refresh(machine):
    machine.catalog["marketplaces"]["live"] = {
        "source_type": "public",
        "source_locator": "x/live",
        "hosts": ["claude", "codex"],
        "plugins": {"net": {}, "off": {"enabled": False}, "work": {"environments": ["work"]}},
    }
    assert machine.run("apply") == 0
    for host in ("claude", "codex"):
        assert set(machine.state(host)["plugins"]) == {"net@live", "tool@market"}
    machine.calls()
    assert machine.run("apply") == 0
    assert machine.calls() == []
    assert machine.run("apply", "--refresh") == 0
    calls = machine.calls()
    assert "claude marketplace update live" in calls
    assert "claude update net@live --scope user" in calls
    assert "codex marketplace upgrade live" in calls


def test_host_provided_marketplace_is_never_changed(machine, capsys):
    machine.catalog["marketplaces"]["corp"] = {
        "source_type": "host-provided",
        "hosts": ["claude", "codex"],
        "plugins": {"wanted": {}},
    }
    machine.add_by_hand("claude", "corp", "theirs")
    assert machine.run("apply") == 0
    assert "codex: host-provided marketplace corp is not available" in capsys.readouterr().err
    assert {"theirs@corp", "wanted@corp"} <= set(machine.state("claude")["plugins"])
    assert not [call for call in machine.calls() if "marketplace" in call and "corp" in call]
    assert ("claude", "corp", "") not in machine.records()
    machine.catalog["marketplaces"]["corp"]["plugins"] = {}
    assert machine.run("apply") == 0
    assert "theirs@corp" in machine.state("claude")["plugins"]
    assert "wanted@corp" not in machine.state("claude")["plugins"]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"source_type": "other"}, "source_type must be one of"),
        ({"source_locator": ""}, "source_locator must be set only"),
        ({"source_locator": "--help"}, "source_locator is not valid"),
        ({"hosts": ["cursor"]}, "cannot register a marketplace"),
        ({"path": "x"}, "unknown keys path"),
        ({"plugins": {"net": {"hosts": ["cursor"]}}}, "hosts that the marketplace does not have"),
        ({"policy": "no"}, "policy must be one of"),
    ],
)
def test_marketplace_that_is_not_valid_is_reported_and_kept(machine, capsys, change, message):
    live = {"source_type": "public", "source_locator": "x/live", "hosts": ["claude"], "plugins": {"net": {}}}
    machine.catalog["marketplaces"]["live"] = live
    machine.run("apply")
    machine.catalog["marketplaces"]["live"] = {**live, **change}
    capsys.readouterr()
    assert machine.run("apply") == 1
    assert message in capsys.readouterr().err
    assert "net@live" in machine.state("claude")["plugins"]


def test_upstream_plugin_is_ignored_with_its_marketplace(machine):
    machine.add_upstream("source", "upstream", plugins=("up", "own"))
    assert machine.run("apply") == 0
    assert {"up@upstream", "own@upstream"} <= set(machine.state("claude")["plugins"])
    machine.catalog["plugins"]["source"]["select"] = {
        "own": {"enabled": True, "policy": "ignore"},
        "up": {"enabled": False},
    }
    machine.calls()
    assert machine.run("apply") == 0
    assert "own@upstream" in machine.state("claude")["plugins"]
    assert "up@upstream" not in machine.state("claude")["plugins"]
    assert "upstream" in machine.state("claude")["marketplaces"]
    assert (machine.output / "claude/upstream").is_dir()


@pytest.mark.parametrize("policy", ["ignore", "remove"])
def test_policy_of_an_upstream_source(machine, policy):
    machine.add_upstream("source", "upstream")
    machine.run("apply")
    machine.catalog["plugins"]["source"]["policy"] = policy
    machine.calls()
    assert machine.run("apply") == 0
    kept = policy == "ignore"
    assert ("up@upstream" in machine.state("claude")["plugins"]) is kept
    assert (machine.output / "claude/upstream").exists() is kept


def test_failed_source_keeps_its_tree_when_another_source_has_the_same_marketplace(machine, capsys):
    machine.add_upstream("source", "upstream")
    machine.run("apply")
    machine.add_upstream("thief", "upstream", plugins=("bad",))
    machine.catalog["plugins"]["source"]["ref"] = "wrong"
    assert machine.run("apply") == 1
    assert "holds the last good tree of source, which failed" in capsys.readouterr().err
    assert "up@upstream" in machine.state("claude")["plugins"]
    assert "bad@upstream" not in machine.state("claude")["plugins"]


@pytest.mark.parametrize("path", ["claude/market/plugins/tool/skills/a/SKILL.md", "codex/market/plugins/tool/x"])
def test_verify_finds_a_changed_tree(machine, capsys, path):
    machine.run("apply")
    (machine.output / path).write_text("changed")
    assert machine.run("verify") == 1
    assert "the built tree changed after the last apply" in capsys.readouterr().err


def test_verify_finds_a_moved_claude_registration(machine, capsys):
    machine.run("apply")
    file = machine.home / ".claude/plugins/known_marketplaces.json"
    file.write_text('{"market": {"installLocation": "/other"}}')
    assert machine.run("verify") == 1
    assert "the registered marketplace path is /other" in capsys.readouterr().err


def test_verify_ignores_files_of_the_host_and_python(machine):
    machine.run("apply")
    copy = next((machine.home / ".codex/plugins/cache/market/tool").iterdir())
    (copy / ".in_use").write_text("")
    (copy / "__pycache__").mkdir()
    (machine.home / ".cursor/plugins/local/tool/__pycache__").mkdir()
    machine.calls()
    assert machine.run("apply") == 0
    assert machine.calls() == []
    assert machine.run("verify") == 0


def test_verify_without_records_fails(machine, capsys):
    assert machine.run("verify") == 1
    assert "no records found" in capsys.readouterr().err


def _rename(machine, **keys):
    machine.authored.joinpath("market").rename(machine.authored / "renamed")
    machine.catalog["marketplaces"] = {"renamed": {"authored": True, **keys}}


def test_renamed_source_that_fails_keeps_the_old_items(machine, capsys):
    machine.add_upstream("old", "upstream")
    machine.run("apply")
    source = machine.catalog["plugins"].pop("old")
    machine.catalog["plugins"]["new"] = {**source, "ref": "wrong"}
    machine.calls()
    assert machine.run("apply") == 1
    assert machine.calls() == []
    assert "up@upstream is not declared. It stays until each source builds" in capsys.readouterr().err
    assert (machine.output / "claude/upstream").is_dir()


def test_renamed_authored_marketplace_that_fails_keeps_the_old_items(machine):
    machine.run("apply")
    records = machine.records()
    _rename(machine, unknown=1)
    machine.calls()
    assert machine.run("apply") == 1
    assert machine.calls() == []
    assert machine.records() == records
    assert (machine.home / ".cursor/plugins/local/tool").is_dir()


@pytest.mark.parametrize("host", ["claude", "codex"])
def test_renamed_plugin_that_does_not_install_keeps_the_old_one(machine, host):
    machine.run("apply")
    _rename(machine)
    machine.fail(f"{host} install tool@renamed", f"{host} add tool@renamed")
    assert machine.run("apply") == 1
    assert "tool@market" in machine.state(host)["plugins"]
    assert (machine.output / host / "market").is_dir()
    (machine.home / "fail").unlink()
    assert machine.run("apply") == 0
    assert list(machine.state(host)["plugins"]) == ["tool@renamed"]
    assert not (machine.output / host / "market").exists()


def test_renamed_copy_that_does_not_install_is_repaired_later(machine):
    machine.run("apply")
    _rename(machine)
    machine.write("tool", {"skills/a/SKILL.md": "two"}, marketplace="renamed")
    machine.fail("agy install")
    assert machine.run("apply") == 1
    (machine.home / "fail").unlink()
    assert machine.run("apply") == 0
    assert (machine.home / ".gemini/config/plugins/tool/skills/a/SKILL.md").read_text() == "two"
    assert {record[1] for record in machine.records()} == {"renamed"}


def test_interrupted_copy_is_updated_later(machine, monkeypatch):
    def interrupt(*_):
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr("ai_content.installer.copy_digest", lambda copy, _: interrupt() if copy.is_dir() else None)
        with pytest.raises(KeyboardInterrupt):
            machine.run("apply")
    machine.write("tool", {"skills/a/SKILL.md": "two"})
    assert machine.run("apply") == 0
    assert (machine.home / ".gemini/config/plugins/tool/skills/a/SKILL.md").read_text() == "two"


@pytest.mark.parametrize("command", ["apply", "plan"])
def test_authored_folder_is_required(machine, command):
    arguments = ["--catalog", "x", "--archives", "x", "--locks", "x", "--home", "x", "--output", "x"]
    with pytest.raises(SystemExit):
        main([command, *arguments])


def test_empty_authored_marketplace_removes_nothing(machine, capsys):
    machine.run("apply")
    shutil.rmtree(machine.authored / "market/tool")
    machine.calls()
    assert machine.run("apply") == 1
    assert machine.calls() == []
    assert "has no plugin folder" in capsys.readouterr().err


def test_ignored_authored_plugin_stays_usable(machine, capsys):
    machine.write("other", {"skills/o/SKILL.md": "x"})
    machine.run("apply")
    machine.catalog["authored_plugins"]["market"] = {"other": {"policy": "ignore"}}
    machine.write("other", {"skills/o/SKILL.md": "y"})
    capsys.readouterr()
    machine.calls()
    assert machine.run("apply") == 0
    assert machine.calls() == []
    assert machine.run("verify") == 0
    assert "other" not in capsys.readouterr().out
    assert (machine.output / "claude/market/plugins/other").is_dir()
    machine.catalog["authored_plugins"]["market"] = {}
    assert machine.run("apply") == 0
    assert (machine.home / ".cursor/plugins/local/other/skills/o/SKILL.md").read_text() == "y"
    assert machine.run("verify") == 0


def test_ignored_copy_is_not_replaced_or_deleted_by_another_marketplace(machine, capsys):
    machine.run("apply")
    machine.authored.joinpath("market").rename(machine.authored / "second")
    machine.write("tool", {"skills/a/SKILL.md": "two"}, marketplace="second")
    machine.catalog["marketplaces"] = {"market": {"policy": "ignore"}, "second": {"authored": True}}
    copies = [machine.home / ".gemini/config/plugins/tool", machine.home / ".cursor/plugins/local/tool"]
    assert machine.run("apply") == 1
    assert "tool@market has the same name, and is not changed" in capsys.readouterr().err
    assert [(copy / "skills/a/SKILL.md").read_text() for copy in copies] == ["one", "one"]
    shutil.rmtree(machine.authored / "second")
    del machine.catalog["marketplaces"]["second"]
    assert machine.run("apply") == 0
    assert [(copy / "skills/a/SKILL.md").read_text() for copy in copies] == ["one", "one"]


def test_changed_source_of_a_downloaded_marketplace_is_applied(machine, capsys):
    live = {"source_type": "public", "source_locator": "x/live", "hosts": ["claude", "codex"], "plugins": {"net": {}}}
    machine.catalog["marketplaces"]["live"] = live
    machine.run("apply")
    live["source_locator"] = "y/live"
    machine.calls()
    # Claude Code refuses the move, and a removal would delete the data of the plugins.
    for command in ("plan", "apply"):
        assert machine.run(command) == 1
        assert "claude plugin marketplace remove live" in capsys.readouterr().err
    assert machine.calls() == ["codex marketplace remove live", "codex marketplace add y/live"]
    assert "net@live" in machine.state("claude")["plugins"]
    machine.edit("claude", lambda state: (state["marketplaces"].pop("live"), state["plugins"].pop("net@live")))
    assert machine.run("apply") == 0
    assert machine.calls() == ["claude marketplace add y/live", "claude install net@live --scope user"]


def test_built_marketplace_that_becomes_a_download(machine, capsys):
    machine.run("apply")
    shutil.rmtree(machine.authored / "market")
    machine.catalog["marketplaces"]["market"] = {
        "source_type": "public",
        "source_locator": "x/market",
        "hosts": ["claude", "codex"],
        "plugins": {"tool": {}},
    }
    assert machine.run("plan") == 1
    assert f"delete {machine.output}/claude/market" not in capsys.readouterr().out
    assert machine.run("apply") == 1
    assert machine.state("codex")["marketplaces"] == {"market": {"path": None}}
    assert not (machine.output / "codex/market").exists()
    assert "tool@market" in machine.state("claude")["plugins"]
    assert (machine.output / "claude/market").is_dir()


@pytest.mark.parametrize("name", ["installed_plugins.json", "known_marketplaces.json"])
def test_damaged_claude_file_changes_nothing(machine, capsys, name):
    machine.run("apply")
    machine.add_by_hand("claude")
    before = machine.state("claude")
    (machine.home / ".claude/plugins" / name).write_text('{"plugins": ')
    machine.calls()
    assert machine.run("apply") == 1
    assert machine.state("claude") == before
    assert machine.calls() == []
    assert f"{name} is not valid" in capsys.readouterr().err


def test_plan_tells_when_codex_lists_need_a_repair(machine, capsys):
    machine.run("apply")
    machine.edit("codex", lambda state: state["marketplaces"]["market"].update(path="/absent"))
    capsys.readouterr()
    assert machine.run("plan") == 1
    captured = capsys.readouterr()
    assert "codex plugin marketplace remove market" in captured.out
    assert "no list is available until apply repairs market" in captured.err
    assert machine.run("apply") == 0


def test_plan_keeps_a_dependency_that_only_the_new_package_has(machine, capsys):
    manifest = {"name": "tool", "version": "1", "dependencies": ["helper"]}
    machine.write("tool", {".claude-plugin/plugin.json": json.dumps(manifest)})
    machine.edit("claude", lambda state: state["plugins"].update({"helper@market": {}}))
    assert machine.run("plan") == 0
    assert "uninstall" not in capsys.readouterr().out


def test_skipped_host_keeps_its_tree(machine):
    machine.run("apply")
    machine.write("tool", {"skills/a/SKILL.md": "two"})
    assert machine.run("apply", "--skip-host", "claude") == 0
    assert (machine.output / "claude/market/plugins/tool/skills/a/SKILL.md").read_text() == "one"
    assert machine.run("verify") == 0


def test_claude_entry_that_the_list_omits_changes_nothing(machine, capsys):
    machine.run("apply")
    machine.add_by_hand("claude")
    before = machine.state("claude")
    file = machine.home / ".claude/plugins/installed_plugins.json"
    file.write_text('{"plugins": {"z@m": [{"scope": "bogus"}]}}')
    machine.calls()
    assert machine.run("apply") == 1
    assert machine.state("claude") == before
    assert machine.calls() == []
    assert "claude does not list z@m" in capsys.readouterr().err


def test_codex_marketplace_with_a_wrong_new_source_stays_registered(machine):
    live = {"source_type": "public", "source_locator": "x/live", "hosts": ["codex"], "plugins": {"net": {}}}
    machine.catalog["marketplaces"]["live"] = live
    machine.run("apply")
    live["source_locator"] = "y/live"
    machine.fail("codex marketplace add y/live")
    machine.calls()
    assert machine.run("apply") == 1
    assert machine.calls() == ["codex marketplace remove live", "codex marketplace add x/live"]
    assert "net@live" in machine.state("codex")["plugins"]


def test_build_error_delays_each_removal(machine):
    machine.write("other", {"a": ""})
    machine.run("apply")
    shutil.rmtree(machine.authored / "market/other")
    machine.catalog["marketplaces"]["bad"] = {"unknown": 1}
    machine.calls()
    assert machine.run("apply") == 1
    assert "other@market" in machine.state("claude")["plugins"]
    del machine.catalog["marketplaces"]["bad"]
    assert machine.run("apply") == 0
    assert "other@market" not in machine.state("claude")["plugins"]


def test_folder_that_you_make_after_a_failed_install_is_reported(machine, capsys):
    machine.fail("agy install")
    assert machine.run("apply") == 1
    (machine.home / "fail").unlink()
    (machine.home / ".gemini/config/plugins/tool").mkdir(parents=True)
    machine.edit("agy", lambda state: state["plugins"].update(tool={}))
    capsys.readouterr()
    assert machine.run("apply") == 0
    assert "after an installation that did not finish" in capsys.readouterr().err


def test_built_in_codex_marketplace_and_its_plugins_stay(machine):
    def change(state):
        state["marketplaces"]["vendor-curated"] = {"path": None, "built_in": True}
        state["plugins"]["mine@vendor-curated"] = {"enabled": True, "version": "1"}

    machine.edit("codex", change)
    machine.add_by_hand("codex")
    assert machine.run("apply") == 0
    assert sorted(machine.state("codex")["marketplaces"]) == ["market", "vendor-curated"]
    assert sorted(machine.state("codex")["plugins"]) == ["mine@vendor-curated", "tool@market"]


def test_each_host_command_is_logged_without_its_arguments(machine, capsys):
    machine.fail("claude install")
    machine.run("apply")
    error = capsys.readouterr().err
    assert "ai-content: claude marketplace add: start\n" in error
    assert re.search(r"^ai-content: claude marketplace add: end status=0 seconds=\d+\.\d$", error, re.M)
    assert re.search(r"^ai-content: claude install: end status=1 seconds=", error, re.M)
