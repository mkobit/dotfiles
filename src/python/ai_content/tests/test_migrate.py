"""Test the move from the earlier plugin bridge. Delete this file together with ``migrate.py``."""

import json
import shutil

import pytest
from test_installer import machine  # noqa: F401 - a fixture

OLD = ".local/share/agent-plugins"
STATE = ".local/state/dotfiles"
OWNERSHIP = f"{STATE}/agent-plugin-ownership"


@pytest.fixture
def old(machine):  # noqa: F811
    """Return a machine that the earlier bridge set up. ``gone`` is not declared now."""
    lines = ["marketplace\tclaude\tmarket\t\towned", "marketplace\tcodex\tmarket\t\towned"]
    root = machine.home / OLD / "marketplace"
    entries = [{"name": name, "source": f"./plugins/{name}"} for name in ("tool", "gone")]
    for folder in (".claude-plugin", ".agents/plugins"):
        (root / folder).mkdir(parents=True)
        (root / folder / "marketplace.json").write_text(json.dumps({"name": "market", "plugins": entries}))
    (machine.home / OLD / "marketplaces/other").mkdir(parents=True)
    for name in ("tool", "gone"):
        (root / "plugins" / name).mkdir(parents=True)
        (root / "plugins" / name / "old").write_text("")
        lines += [f"plugin\t{host}\tmarket\t{name}\towned" for host in ("antigravity", "claude", "codex")]
        shutil.copytree(root / "plugins" / name, machine.home / ".gemini/config/plugins" / name)
    for host in ("claude", "codex"):

        def change(state):
            state["marketplaces"]["market"] = {"path": str(root)}
            state["plugins"].update({f"{name}@market": {"enabled": True, "version": "1"} for name in ("tool", "gone")})

        machine.edit(host, change)
    machine.edit("agy", lambda state: state["plugins"].update({"tool": {}, "gone": {}}))
    machine.catalog["marketplaces"]["dotfiles"] = {"authored": True}
    machine.write("local", {"a": "new"}, marketplace="dotfiles")
    for name, marker in (("local", "local\n"), ("stale", "stale\n"), ("mine", None), ("copied", "other\n")):
        folder = machine.home / ".cursor/plugins/local" / name
        folder.mkdir(parents=True)
        (folder / "old").write_text("")
        if marker is not None:
            (folder / ".dotfiles-cursor-local").write_text(marker)
    ownership = machine.home / OWNERSHIP
    ownership.parent.mkdir(parents=True)
    ownership.write_text("\n".join(lines) + "\n")
    for name in ("agent-plugin-receipts.json", "agent-plugin-capability-ownership.json", "agent-plugin-deselected"):
        ownership.with_name(name).write_text("{}")
    return machine


def _left(machine):  # noqa: F811
    return sorted(path.name for path in (machine.home / STATE).glob("[!.]*")), (machine.home / OLD).exists()


def test_first_apply_moves_the_machine_to_the_new_trees(old, capsys):
    assert old.run("apply") == 0
    for host in ("claude", "codex"):
        state = old.state(host)
        assert {name: item["path"] for name, item in state["marketplaces"].items()} == {
            "market": f"{old.output}/{host}/market",
            "dotfiles": f"{old.output}/{host}/dotfiles",
        }
        assert sorted(state["plugins"]) == ["local@dotfiles", "tool@market"]
    assert sorted(old.state("agy")["plugins"]) == ["local", "tool"]
    local = old.home / ".cursor/plugins/local"
    assert sorted(path.name for path in local.iterdir()) == ["copied", "local", "mine", "tool"]
    assert (local / "local/a").read_text() == "new"
    assert not (local / "local/.dotfiles-cursor-local").exists()
    assert _left(old) == (["ai-content.json"], False)
    assert "was changed" not in capsys.readouterr().err
    assert old.run("verify") == 0
    old.calls()
    assert old.run("apply") == 0
    assert old.calls() == []


def test_plan_shows_the_move_and_writes_nothing(old, capsys):
    before = _left(old)
    assert old.run("plan") == 0
    out = capsys.readouterr().out
    for text in (
        "claude plugin uninstall gone@market",
        "agy plugin uninstall gone",
        "local/stale",
        f"{OLD}/marketplace\n",
    ):
        assert text in out
    assert _left(old) == before


def test_plan_shows_the_old_trees_that_claude_names_in_its_file(old, capsys):
    path = old.home / ".claude/plugins/known_marketplaces.json"
    path.write_text(json.dumps({"market": {"installLocation": f"{old.home}/{OLD}/marketplace"}}))
    assert old.run("plan") == 0
    assert f"delete {old.home}/{OLD}/marketplace\n" in capsys.readouterr().out


def test_a_build_error_removes_nothing_that_the_bridge_owned(old):
    old.add_upstream("up", "upstream")
    old.catalog["plugins"]["up"]["sha256"] = "0" * 64
    names = (["ai-content.json", *_left(old)[0]], True)
    assert old.run("apply") == 1
    for host in ("claude", "codex"):
        assert "gone@market" in old.state(host)["plugins"]
    assert "gone" in old.state("agy")["plugins"]
    assert (old.home / ".cursor/plugins/local/stale").is_dir()
    assert _left(old) == (sorted(names[0]), True)
    # The next good run completes the move.
    del old.catalog["plugins"]["up"]
    (old.locks / "up.json").unlink()
    assert old.run("apply") == 0
    assert "gone" not in old.state("agy")["plugins"]
    assert _left(old) == (["ai-content.json"], False)


def test_old_trees_stay_while_a_host_uses_them(old):
    old.catalog["marketplaces"]["hand"] = {"policy": "ignore"}
    path = str(old.home / OLD / "marketplaces/other")
    old.edit("claude", lambda state: state["marketplaces"].update(hand={"path": path}))
    assert old.run("apply") == 0
    assert _left(old)[1]


def test_old_trees_stay_while_a_command_is_missing(old):
    (old.bin / "codex").unlink()
    assert old.run("apply") == 0
    assert _left(old)[1]
    old.command("codex")
    assert old.run("apply") == 0
    assert _left(old) == (["ai-content.json"], False)


def test_old_trees_stay_while_a_file_of_a_missing_command_names_them(old):
    (old.home / OWNERSHIP).write_text("")
    config = old.home / ".codex/config.toml"
    config.parent.mkdir(exist_ok=True)
    config.write_text(f'[marketplaces.market]\nsource = "{old.home}/{OLD}/marketplace"\n')
    (old.bin / "codex").unlink()
    assert old.run("apply") == 0
    assert _left(old)[1]
    config.write_text("")
    assert old.run("apply") == 0
    assert _left(old) == (["ai-content.json"], False)


def test_symlinked_cursor_folder_stops_only_cursor(old, tmp_path, capsys):
    (old.home / ".cursor").rename(tmp_path / "cursor")
    (old.home / ".cursor").symlink_to(tmp_path / "cursor")
    assert old.run("apply") == 1
    assert "cursor: refusing symlink" in capsys.readouterr().err
    assert sorted(old.state("claude")["plugins"]) == ["local@dotfiles", "tool@market"]


def test_older_line_of_a_bridge_marketplace_proves_ownership(old):
    (old.home / OWNERSHIP).write_text("plugin\tantigravity\tdotfiles\tgone\n")
    assert old.run("apply") == 0
    assert "gone" not in old.state("agy")["plugins"]


@pytest.mark.parametrize(
    "line",
    [
        "plugin\tantigravity\tmarket\tgone",
        "plugin\tantigravity\tmarket\tgone\tambiguous",
        "marketplace\tantigravity\tmarket\tgone\towned",
    ],
)
def test_a_line_that_does_not_prove_ownership_removes_nothing(old, line):
    (old.home / OWNERSHIP).write_text(line + "\n")
    assert old.run("apply") == 0
    assert "gone" in old.state("agy")["plugins"]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda ai: ai.update(plugin_bridge={}), "ai.plugin_bridge is not used"),
        (lambda ai: ai["plugins"].update(own={"description": "x"}), "is now ai.authored_plugins.<marketplace>.own"),
        (lambda ai: ai.update(plugin_manifest_paths={}), "ai.plugin_manifest_paths"),
        (lambda ai: ai["plugins"].update(up={"path": "x"}), "ai.plugins.up.path is not used"),
        (lambda ai: ai["plugins"].update(up={"retired": True}), "ai.plugins.up.retired is not used"),
    ],
)
def test_old_catalog_keys_stop_the_run(old, capsys, change, message):
    change(old.catalog)
    before = _left(old)
    assert old.run("apply") == 1
    error = capsys.readouterr().err
    assert message in error
    assert "chezmoi init" in error
    assert old.calls() == []
    assert _left(old) == before


@pytest.mark.parametrize(
    ("arguments", "refreshed"),
    [
        ("chezmoi apply -R", True),
        ("chezmoi apply -vR", True),
        ("chezmoi apply --refresh-externals", True),
        ("chezmoi apply --refresh-externals=always", True),
        ("chezmoi apply --refresh-externals=never", False),
        ("chezmoi apply -- -R", False),
        ("chezmoi apply", False),
    ],
)
def test_chezmoi_refresh_updates_remote_marketplaces(machine, monkeypatch, arguments, refreshed):  # noqa: F811
    machine.catalog["marketplaces"]["remote"] = {
        "source_type": "public",
        "source_locator": "owner/remote",
        "hosts": ["claude"],
        "plugins": {"up": {}},
    }
    assert machine.run("apply") == 0
    machine.calls()
    monkeypatch.setenv("CHEZMOI_ARGS", arguments)
    assert machine.run("apply") == 0
    assert ("claude marketplace update remote" in machine.calls()) is refreshed


@pytest.mark.parametrize(
    ("old_table", "message"),
    [
        ({"skills": {"external": {}}}, 'ai.skills.external is now ai.plugins with kind = "skills"'),
        ({"agents": {"external": {}}}, 'ai.agents.external is now ai.plugins with kind = "agents"'),
        ({"skills": {"hosts": {}}}, "ai.skills.hosts is now ai.archive_hosts"),
    ],
)
def test_old_skill_and_agent_keys_stop_the_run(machine, capsys, old_table, message):  # noqa: F811
    machine.catalog.update(old_table)
    assert machine.run("apply") == 1
    assert message in capsys.readouterr().err
    assert machine.calls() == []


def test_content_overrides_of_skills_are_not_old(machine):  # noqa: F811
    machine.catalog["skills"] = {"content": {"a": {"description": "x"}}}
    assert machine.run("apply") == 0
