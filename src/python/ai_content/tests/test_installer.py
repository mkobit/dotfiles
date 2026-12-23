"""Test ``apply`` and ``plan`` with fake host commands and a temporary HOME."""

import json
import shutil

import pytest
from workspace import HOSTS, snapshot

SKILL = "skills/a/SKILL.md"
COPIES = (".gemini/config/plugins/tool", ".cursor/plugins/local/tool")
DOWNLOAD = {
    "installation_method": "host_download",
    "source_locator": "x/live",
    "hosts": ["claude", "codex"],
    "plugins": {"net": {}},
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
    for copy in COPIES:
        assert (machine.home / copy / SKILL).read_text() == "one"
    assert machine.records() == {
        "antigravity:tool",
        "claude:market",
        "claude:tool@market",
        "codex:market",
        "codex:tool@market",
        ".cursor/plugins/local/tool",
    }
    capsys.readouterr()
    before = snapshot(machine.home)
    assert machine.run("apply") == 0
    assert machine.calls() == []
    assert capsys.readouterr() == ("", "")
    after = snapshot(machine.home)
    assert {path for path in before if before[path] != after.get(path)} <= {"calls"}


def test_plan_lists_each_change_and_writes_nothing(machine, capsys):
    machine.add_by_hand("claude")
    machine.add_by_hand("codex")
    machine.arguments()  # writes the catalog
    before = snapshot(machine.root)
    assert machine.run("plan") == 0
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == len(set(lines))
    for line in (
        f"write {machine.output}/claude/market",
        f"claude plugin marketplace add {machine.output}/claude/market",
        "claude plugin install tool@market --scope user",
        "claude plugin uninstall mine@hand --scope user",
        "claude plugin marketplace remove hand",
        "codex plugin remove mine@hand",
        "codex plugin marketplace remove hand",
        f"write {machine.home}/.cursor/plugins/local/tool",
    ):
        assert line in lines
    assert snapshot(machine.root) == before


def test_changed_content_updates_each_copy(machine, capsys):
    machine.run("apply")
    machine.calls()
    machine.write({f"tool/{SKILL}": "two"})
    capsys.readouterr()
    assert machine.run("plan") == 0
    assert f"write {machine.output}/claude/market" in capsys.readouterr().out
    assert machine.run("apply") == 0
    assert machine.calls() == [
        f"agy install {machine.output}/antigravity/market/plugins/tool",
        "codex add tool@market",
    ]
    for copy in COPIES:
        assert (machine.home / copy / SKILL).read_text() == "two"
    machine.run("apply")
    assert machine.calls() == []


@pytest.mark.parametrize("host", ["claude", "codex"])
def test_undeclared_marketplace_and_plugin_are_removed(machine, host):
    machine.run("apply")
    machine.add_by_hand(host)
    assert machine.run("apply") == 0
    assert list(machine.state(host)["marketplaces"]) == ["market"]
    assert list(machine.state(host)["plugins"]) == ["tool@market"]


@pytest.mark.parametrize("host", ["claude", "codex"])
def test_ignored_marketplace_and_its_plugins_stay(machine, capsys, host):
    machine.add_by_hand(host)
    machine.catalog["marketplaces"]["hand"] = {"installation_method": "preinstalled"}
    assert machine.run("apply") == 0
    assert "hand" in machine.state(host)["marketplaces"]
    assert "mine@hand" in machine.state(host)["plugins"]
    assert "hand" not in capsys.readouterr().err


@pytest.mark.parametrize("host", ["claude", "codex"])
def test_preinstalled_marketplace_gets_its_declared_plugins(machine, host):
    machine.add_by_hand(host)
    machine.catalog["marketplaces"]["hand"] = {"installation_method": "preinstalled", "plugins": {"wanted": {}}}
    assert machine.run("apply") == 0
    assert {"mine@hand", "wanted@hand"} <= set(machine.state(host)["plugins"])
    assert not [call for call in machine.calls() if "marketplace" in call and "hand" in call]
    del machine.catalog["marketplaces"]["hand"]["plugins"]["wanted"]
    assert machine.run("apply") == 0
    assert "wanted@hand" not in machine.state(host)["plugins"]
    assert "mine@hand" in machine.state(host)["plugins"]
    assert "hand" in machine.state(host)["marketplaces"]


def test_plugins_of_a_preinstalled_marketplace_wait_until_it_is_registered(machine, capsys):
    machine.catalog["marketplaces"]["hand"] = {"installation_method": "preinstalled", "plugins": {"wanted": {}}}
    assert machine.run("apply") == 0
    assert "skip the claude plugins of hand" in capsys.readouterr().out
    assert "wanted@hand" not in machine.state("claude")["plugins"]
    machine.add_by_hand("claude")
    assert machine.run("apply") == 0
    assert "wanted@hand" in machine.state("claude")["plugins"]


def test_built_marketplace_that_becomes_ignored_stays_registered(machine):
    machine.run("apply")
    machine.catalog["marketplaces"]["market"]["installation_method"] = "preinstalled"
    assert machine.run("apply") == 0
    for host in ("claude", "codex"):
        assert "tool@market" in machine.state(host)["plugins"]
        assert (machine.output / host / "market").is_dir()


def test_removed_plugin_leaves_each_host_but_its_marketplace_stays(machine):
    machine.write({"other/a": ""})
    machine.run("apply")
    shutil.rmtree(machine.authored / "market/other")
    assert machine.run("apply") == 0
    for host in ("claude", "codex"):
        assert list(machine.state(host)["plugins"]) == ["tool@market"]
        assert list(machine.state(host)["marketplaces"]) == ["market"]
    assert not (machine.home / ".codex/plugins/cache/market/other").exists()
    assert list(machine.state("agy")["plugins"]) == ["tool"]
    assert not (machine.home / ".cursor/plugins/local/other").exists()
    assert not [record for record in machine.records() if "other" in record]


def test_removed_marketplace_leaves_each_host_and_its_trees_are_deleted(machine):
    machine.write({"other/a": ""}, marketplace="second")
    machine.catalog["marketplaces"]["second"] = {"installation_method": "authored"}
    machine.run("apply")
    assert (machine.output / "claude/second").is_dir()
    shutil.rmtree(machine.authored / "second")
    del machine.catalog["marketplaces"]["second"]
    machine.calls()
    assert machine.run("apply") == 0
    calls = machine.calls()
    assert calls.index("claude uninstall other@second --scope user") < calls.index("claude marketplace remove second")
    for host in HOSTS:
        assert [path.name for path in (machine.output / host).iterdir()] == ["market"]
    assert not [record for record in machine.records() if "second" in record]
    machine.run("apply")
    assert machine.calls() == []


def test_renamed_marketplace_is_replaced_in_one_run(machine):
    machine.run("apply")
    machine.authored.joinpath("market").rename(machine.authored / "renamed")
    machine.catalog["marketplaces"] = {"renamed": {"installation_method": "authored"}}
    assert machine.run("apply") == 0
    for host in ("claude", "codex"):
        assert list(machine.state(host)["plugins"]) == ["tool@renamed"]
        assert list(machine.state(host)["marketplaces"]) == ["renamed"]
    assert (machine.home / ".cursor/plugins/local/tool").is_dir()
    assert list(machine.state("agy")["plugins"]) == ["tool"]


@pytest.mark.parametrize("catalog", [{}, {"plugins": {}}, {"plugins": {}, "marketplaces": {}, "default_hosts": []}])
def test_empty_catalog_changes_nothing(machine, capsys, catalog):
    machine.run("apply")
    machine.add_by_hand("claude")
    machine.catalog = catalog
    machine.arguments()
    before = snapshot(machine.home)
    assert machine.run("apply") == 1
    assert "the catalog declares no plugins and no marketplaces" in capsys.readouterr().err
    assert snapshot(machine.home) == before


def test_content_error_changes_nothing(machine):
    machine.write({"other/a": ""})
    machine.run("apply")
    machine.add_by_hand("claude")
    shutil.rmtree(machine.authored / "market/other")
    machine.write({f"tool/{SKILL}": "two"})
    machine.add_upstream("bad", "upstream")
    (machine.sources / "bad/up/link").symlink_to("/etc")
    machine.arguments()
    before = snapshot(machine.home)
    assert machine.run("apply") == 1
    assert snapshot(machine.home) == before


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


@pytest.mark.parametrize("answer", ['{"plugins": []}', "x"])
def test_list_with_an_unknown_shape_changes_nothing(machine, capsys, answer):
    (machine.bin / "claude").write_text(f"#!/bin/sh\necho '{answer}'\n")
    machine.add_by_hand("claude")
    assert machine.run("apply") == 1
    assert "claude returned an unknown list" in capsys.readouterr().err
    assert machine.state("codex")["plugins"]


def test_missing_command_keeps_the_records_and_the_trees(machine, capsys):
    machine.run("apply")
    records = machine.records()
    (machine.bin / "claude").unlink()
    shutil.rmtree(machine.authored / "market")
    machine.catalog["marketplaces"] = {"other": {"installation_method": "preinstalled"}}
    assert machine.run("apply") == 0
    assert "claude: the command is not installed" in capsys.readouterr().err
    assert machine.records() == {record for record in records if record.startswith("claude:")}
    assert (machine.output / "claude/market").is_dir()
    assert not (machine.output / "codex/market").exists()


@pytest.mark.parametrize("failure", ["claude install", "codex add", "agy install"])
def test_next_apply_repairs_a_failed_command(machine, capsys, failure):
    machine.fail(failure)
    assert machine.run("apply") == 1
    host = {"agy": "antigravity"}.get(failure.split()[0], failure.split()[0])
    assert f"ai-content: {host}: {failure.replace(' ', ' plugin ')}" in capsys.readouterr().err
    machine.fail()
    machine.calls()
    assert machine.run("apply") == 0
    (call,) = machine.calls()
    assert call.startswith(failure)
    assert all("tool" in next(iter(machine.state(name)["plugins"])) for name in ("claude", "codex", "agy"))


@pytest.mark.parametrize("host", ["claude", "codex", "agy"])
def test_drift_on_a_host_is_repaired(machine, host):
    machine.run("apply")
    name = "tool" if host == "agy" else "tool@market"
    machine.edit(host, lambda state: state["plugins"][name].update(enabled=False))
    machine.write({f"tool/{SKILL}": "two"})
    assert machine.run("apply") == 0
    assert machine.state(host)["plugins"][name].get("enabled", True) is True
    machine.edit(host, lambda state: state["plugins"].pop(name))
    assert machine.run("apply") == 0
    assert name in machine.state(host)["plugins"]
    copies = {
        "codex": next((machine.home / ".codex/plugins/cache/market/tool").iterdir()),
        "agy": machine.home / ".gemini/config/plugins/tool",
        "claude": machine.output / "claude/market/plugins/tool",
    }
    assert (copies[host] / SKILL).read_text() == "two"
    machine.calls()
    machine.run("apply")
    assert machine.calls() == []


def test_edited_or_deleted_folder_is_replaced(machine):
    machine.run("apply")
    copy = machine.home / ".cursor/plugins/local/tool"
    (copy / SKILL).write_text("mine")
    (copy / "extra").touch()
    machine.run("apply")
    assert (copy / SKILL).read_text() == "one"
    assert not (copy / "extra").exists()
    shutil.rmtree(copy)
    machine.run("apply")
    assert (copy / SKILL).read_text() == "one"


def test_marketplace_moves_to_a_new_path(machine):
    machine.run("apply")
    old, machine.output = machine.output, machine.home / "moved"
    machine.calls()
    assert machine.run("apply") == 0
    # A removal from Claude Code would delete the data of the plugins.
    assert machine.calls() == [
        f"claude marketplace add {machine.output}/claude/market",
        "codex marketplace remove market",
        f"codex marketplace add {machine.output}/codex/market",
    ]
    assert old.is_dir()


def test_project_plugin_and_its_marketplace_stay(machine):
    machine.add_by_hand("claude")
    machine.edit("claude", lambda state: state["plugins"]["mine@hand"].update(scope="project"))
    assert machine.run("apply") == 0
    assert "mine@hand" in machine.state("claude")["plugins"]


def test_marketplace_of_a_project_plugin_keeps_its_tree(machine):
    machine.write({"other/a": ""}, marketplace="second")
    machine.catalog["marketplaces"]["second"] = {"installation_method": "authored"}
    machine.run("apply")
    machine.edit("claude", lambda state: state["plugins"]["other@second"].update(scope="project"))
    shutil.rmtree(machine.authored / "second")
    del machine.catalog["marketplaces"]["second"]
    assert machine.run("apply") == 0
    assert "other@second" in machine.state("claude")["plugins"]
    assert (machine.output / "claude/second").is_dir()
    assert not (machine.output / "codex/second").exists()


def test_plugins_that_a_person_added_without_a_marketplace_stay(machine):
    for folder in (".cursor/plugins/local/mine", ".gemini/config/plugins/mine"):
        (machine.home / folder).mkdir(parents=True)
    machine.edit("agy", lambda state: state["plugins"].update(mine={}))
    assert machine.run("apply") == 0
    assert sorted(machine.state("agy")["plugins"]) == ["mine", "tool"]
    assert (machine.home / ".cursor/plugins/local/mine").is_dir()


def test_declared_folder_replaces_a_folder_with_the_same_name(machine):
    folder = machine.home / ".cursor/plugins/local/tool"
    folder.mkdir(parents=True)
    (folder / "mine").write_text("mine")
    assert machine.run("apply") == 0
    assert (folder / SKILL).read_text() == "one"
    assert not (folder / "mine").exists()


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


@pytest.mark.parametrize(
    "text",
    [
        "",
        "{}",
        '{"version": 3, "items": {}}',
        '{"version": 2, "items": [1]}',
        '{"version": 1, "items": [1]}',
        '{"version": 2, "items": {"Documents/x": "cursor"}}',
        '{"version": 2, "items": {".claude/skills/..": "claude"}}',
        '{"version": 2, "items": {".claude/skills/": "claude"}}',
    ],
)
def test_damaged_state_stops_the_run(machine, text):
    machine.run("apply")
    machine.state_file.write_text(text)
    machine.write({f"tool/{SKILL}": "two"})
    machine.arguments()
    before = snapshot(machine.home)
    assert machine.run("apply") == 1
    assert snapshot(machine.home) == before


def test_skipped_host_is_not_changed(machine):
    machine.run("apply")
    records = machine.records()
    machine.calls()
    shutil.rmtree(machine.authored / "market/tool")
    machine.write({"other/a": ""})
    assert machine.run("apply", "--skip-host", "antigravity", "--skip-host", "cursor") == 0
    assert not [call for call in machine.calls() if call.startswith("agy")]
    assert (machine.output / "antigravity/market/plugins/tool").is_dir()
    assert (machine.home / ".cursor/plugins/local/tool").is_dir()
    assert {"antigravity:tool", ".cursor/plugins/local/tool"} <= machine.records() & records


def test_downloaded_marketplace_is_registered_and_updated_only_with_refresh(machine):
    plugins = {
        "net": {},
        "off": {"hosts": []},
        "one": {"hosts": ["codex", "cursor"]},
    }
    machine.catalog["marketplaces"]["live"] = {**DOWNLOAD, "plugins": plugins}
    assert machine.run("apply") == 0
    assert set(machine.state("claude")["plugins"]) == {"net@live", "tool@market"}
    assert set(machine.state("codex")["plugins"]) == {"net@live", "one@live", "tool@market"}
    machine.calls()
    assert machine.run("apply") == 0
    assert machine.calls() == []
    assert machine.run("apply", "--refresh") == 0
    assert machine.calls() == [
        "claude marketplace update live",
        "claude update net@live --scope user",
        "codex marketplace upgrade live",
        "codex add net@live",
        "codex add one@live",
    ]
    del plugins["off"]["hosts"]
    assert machine.run("apply") == 0
    assert "off@live" in machine.state("claude")["plugins"]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"source_locator": ""}, "source_locator is missing or not valid"),
        ({"source_locator": "--help"}, "source_locator is missing or not valid"),
        ({"path": "x"}, "unknown keys path"),
        ({"plugins": {"net": {"order": 1}}}, "unknown keys order"),
        ({"plugins": {"Net": {}}}, "invalid name"),
        ({"installation_method": "none"}, "must be authored, host_download, or preinstalled"),
    ],
)
def test_marketplace_that_is_not_valid_is_an_error(machine, capsys, change, message):
    machine.catalog["marketplaces"]["live"] = {**DOWNLOAD, **change}
    assert machine.run("apply") == 1
    assert message in capsys.readouterr().err
    assert machine.calls() == []


def test_downloaded_marketplace_with_the_name_of_a_built_one_is_an_error(machine, capsys):
    machine.add_upstream("source", "live")
    machine.catalog["marketplaces"]["live"] = DOWNLOAD
    assert machine.run("apply") == 1
    assert "claude marketplace live has more than one source" in capsys.readouterr().err


def test_changed_address_of_a_downloaded_marketplace(machine, capsys):
    machine.catalog["marketplaces"]["live"] = dict(DOWNLOAD)
    machine.run("apply")
    machine.catalog["marketplaces"]["live"]["source_locator"] = "y/live"
    # Claude Code refuses the move, and a removal would delete the data of the plugins.
    for _ in range(2):
        machine.calls()
        assert machine.run("apply") == 1
        assert "claude: claude plugin marketplace add y/live failed" in capsys.readouterr().err
    assert machine.calls() == ["claude marketplace add y/live"]
    assert "net@live" in machine.state("claude")["plugins"]
    machine.edit("claude", lambda state: (state["marketplaces"].pop("live"), state["plugins"].pop("net@live")))
    assert machine.run("apply") == 0
    assert machine.calls() == ["claude marketplace add y/live", "claude install net@live --scope user"]


def test_built_marketplace_that_becomes_a_download(machine):
    machine.run("apply")
    shutil.rmtree(machine.authored / "market")
    machine.catalog["marketplaces"]["market"] = {**DOWNLOAD, "source_locator": "x/market", "plugins": {"tool": {}}}
    assert machine.run("apply") == 1
    assert machine.state("codex")["marketplaces"] == {"market": {"path": None}}
    assert not (machine.output / "codex/market").exists()
    # Claude Code still reads the tree.
    assert "tool@market" in machine.state("claude")["plugins"]
    assert (machine.output / "claude/market").is_dir()


def test_built_in_codex_marketplace_and_its_plugins_stay(machine):
    def change(state):
        state["marketplaces"]["vendor-curated"] = {"path": None, "built_in": True}
        state["plugins"]["mine@vendor-curated"] = {"enabled": True, "version": "1"}

    machine.edit("codex", change)
    machine.add_by_hand("codex")
    assert machine.run("apply") == 0
    assert sorted(machine.state("codex")["marketplaces"]) == ["market", "vendor-curated"]
    assert sorted(machine.state("codex")["plugins"]) == ["mine@vendor-curated", "tool@market"]


def test_upstream_marketplace_is_installed_and_removed(machine):
    machine.add_upstream("source", "upstream")
    assert machine.run("apply") == 0
    assert "up@upstream" in machine.state("claude")["plugins"]
    machine.catalog["plugins"]["source"]["installation_method"] = "none"
    assert machine.run("apply") == 0
    assert list(machine.state("claude")["marketplaces"]) == ["market"]
    assert not (machine.output / "claude/upstream").exists()


# TEMPORARY: delete the tests below together with migrate.py.


def _version_1(machine):
    """Rewrite the state in the first format."""
    items = json.loads(machine.state_file.read_text())["items"]
    records, folders = [], {}
    for key, value in items.items():
        host, _, item = key.partition(":")
        plugin, _, marketplace = item.rpartition("@")
        if key.startswith(".cursor/plugins"):
            records.append({"host": "cursor", "marketplace": "market", "plugin": key.split("/")[-1], "digest": "x"})
        elif not item:
            folders[key] = {"host": value, "source": "x", "digest": "x"}
        elif host == "antigravity":
            records.append({"host": host, "marketplace": "market", "plugin": item, "digest": value})
        elif plugin:
            records.append({"host": host, "marketplace": marketplace, "plugin": plugin, "digest": value})
        else:
            records.append({"host": host, "marketplace": item, "plugin": "", "locator": value})
    machine.state_file.write_text(json.dumps({"version": 1, "items": records, "trees": {}, "folders": folders}))


def test_first_state_format_is_converted(machine, capsys):
    machine.write({"other/a": ""})
    machine.catalog["marketplaces"]["live"] = DOWNLOAD
    machine.run("apply")
    records = machine.records()
    _version_1(machine)
    machine.calls()
    capsys.readouterr()
    assert machine.run("apply") == 0
    assert (machine.calls(), capsys.readouterr().out) == ([], "")
    assert machine.records() == records

    _version_1(machine)
    shutil.rmtree(machine.authored / "market/other")
    assert machine.run("apply") == 0
    assert list(machine.state("agy")["plugins"]) == ["tool"]
    assert not (machine.home / ".cursor/plugins/local/other").exists()


@pytest.mark.parametrize("failure", ["", "codex", "missing"])
def test_files_of_the_earlier_bridge_are_deleted_after_the_move(machine, failure):
    old = machine.home / ".local/share/agent-plugins/marketplace"
    machine.run("apply")
    machine.output.joinpath("codex/market").rename(machine.home / "codex-market")
    old.parent.mkdir(parents=True)
    machine.home.joinpath("codex-market").rename(old)
    machine.edit("codex", lambda state: state["marketplaces"]["market"].update(path=str(old)))
    ownership = machine.state_file.with_name("agent-plugin-ownership")
    ownership.touch()
    if failure == "missing":
        (machine.bin / "codex").unlink()
    elif failure:
        machine.fail("codex marketplace add")
    assert machine.run("apply") == (1 if failure == "codex" else 0)
    assert old.parent.exists() is bool(failure)
    assert ownership.exists() is bool(failure)


@pytest.mark.parametrize(
    ("table", "value", "message"),
    [
        ("marketplaces", {"live": {"source_type": "public"}}, "ai.marketplaces.live.source_type is not used"),
        ("marketplaces", {"live": {"order": 1}}, "ai.marketplaces.live.order is not used"),
        (
            "marketplaces",
            {"corp": {"source_type": "host-provided"}},
            'replace the keys with installation_method = "preinstalled"',
        ),
        ("marketplaces", {"live": {"authored": True}}, 'live.authored is now installation_method = "authored"'),
        ("marketplaces", {"live": {"policy": "ignore"}}, 'live.policy is now installation_method = "preinstalled"'),
        ("plugins", {"pack": {"url": "x"}}, "ai.plugins.pack.url is now url_format"),
        ("plugin_bridge", {}, "ai.plugin_bridge is not used"),
    ],
)
def test_old_key_stops_the_run(machine, capsys, table, value, message):
    machine.catalog[table] = value
    assert machine.run("apply") == 1
    assert message in capsys.readouterr().err
    assert machine.calls() == []
