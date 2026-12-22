"""Test upstream skills and agents through the command line, with archives and a temporary home."""

import hashlib
import io
import json
import tarfile

import pytest
from test_installer import machine  # noqa: F401 - a fixture

ALL_AGENT_PATHS = [
    ".claude/agents/people/helper.md",
    ".codex/agents/people/helper.toml",
    ".cursor/skills/helper/SKILL.md",
    ".gemini/antigravity-cli/skills/helper/SKILL.md",
]
AGENT = '---\nname: The Helper\ndescription: Helps "you": fast\ntools: Bash\n---\n\nDo it.\n\tC:\\x\n'
SKILL = "---\nname: extra\ndescription: d\n---\ntext\n"


def _add(machine, name, kind, files, select, **keys):  # noqa: F811
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for path, content in files.items():
            info = tarfile.TarInfo(f"top/{path}")
            info.size, info.mode = len(content), 0o755 if path.endswith(".sh") else 0o644
            archive.addfile(info, io.BytesIO(content.encode()))
    data = buffer.getvalue()
    (machine.archives / f"{name}.tar.gz").write_bytes(data)
    machine.catalog["plugins"][name] = {
        "installation_method": "chezmoi_external",
        "kind": kind,
        "repo": "owner/repo",
        "ref": "a" * 40,
        "sha256": hashlib.sha256(data).hexdigest(),
        "select": select,
        **keys,
    }
    machine.run("lock")


def _add_agent(machine, content=AGENT, **keys):  # noqa: F811
    _add(machine, "people", "agents", {"team/helper.md": content}, {"team/helper": {"enabled": True}}, **keys)


def _add_skill(machine, plugin="tool", **selection):  # noqa: F811
    machine.catalog["authored_plugins"] = {"market": {"tool": {}}}
    target = {"plugin": plugin} if plugin else {}
    files = {"skills/extra/SKILL.md": SKILL, "skills/extra/run.sh": "#!/bin/sh\n", "other/secret.sh": "x"}
    _add(machine, "pack", "skills", files, {"extra": {"enabled": True, **target, **selection}})


def _files(machine):  # noqa: F811
    folders = [".claude/agents", ".claude/skills", ".codex/agents", ".codex/skills", ".cursor/skills"]
    folders.append(".gemini/antigravity-cli/skills")
    return sorted(
        path.relative_to(machine.home).as_posix()
        for folder in folders
        for path in (machine.home / folder).rglob("*")
        if path.is_file()
    )


def _lock(machine, name):  # noqa: F811
    return json.loads((machine.locks / f"{name}.json").read_text())["items"]


def test_agent_gets_the_format_of_each_host(machine):  # noqa: F811
    _add_agent(machine)
    assert machine.run("apply") == 0
    assert _files(machine) == ALL_AGENT_PATHS
    texts = [(machine.home / path).read_text() for path in ALL_AGENT_PATHS]
    skill = '---\nname: helper\ndescription: Helps "you": fast\n---\n\nDo it.\n\tC:\\x\n'
    role = 'name = "helper"\ndescription = "Helps \\"you\\": fast"\ndeveloper_instructions = "Do it.\\n\\tC:\\\\x"\n'
    assert texts == [AGENT, role, skill, skill]
    assert machine.run("verify") == 0


def test_second_apply_changes_nothing(machine, capsys):  # noqa: F811
    _add_agent(machine)
    _add_skill(machine, plugin=None)
    machine.run("apply")
    machine.calls()
    capsys.readouterr()
    assert machine.run("apply") == 0
    assert capsys.readouterr().out == ""
    assert machine.calls() == []


def test_plan_writes_nothing(machine, capsys):  # noqa: F811
    _add_agent(machine)
    capsys.readouterr()
    assert machine.run("plan") == 0
    assert f"copy people to {machine.home}/.claude/agents/people" in capsys.readouterr().out.splitlines()
    assert _files(machine) == []
    assert not (machine.home / ".local/state").exists()


def test_agent_that_is_not_enabled_is_removed(machine):  # noqa: F811
    _add_agent(machine)
    machine.run("apply")
    mine = machine.home / ".cursor/skills/mine/SKILL.md"
    mine.parent.mkdir()
    mine.write_text("mine")
    machine.catalog["plugins"]["people"]["select"]["team/helper"]["enabled"] = False
    assert machine.run("apply") == 0
    assert _files(machine) == [".cursor/skills/mine/SKILL.md"]
    assert not (machine.home / ".claude/agents/people").exists()


@pytest.mark.parametrize("change", ["undeclared", "none", "remove", "hosts"])
def test_source_that_is_deselected_is_removed(machine, change):  # noqa: F811
    _add_agent(machine)
    machine.run("apply")
    plugins = machine.catalog["plugins"]
    if change == "undeclared":
        del plugins["people"]
    elif change == "none":
        plugins["people"]["installation_method"] = "none"
    elif change == "remove":
        plugins["people"]["policy"] = "remove"
    else:
        plugins["people"]["hosts"] = ["claude"]
    assert machine.run("apply") == 0
    assert _files(machine) == (ALL_AGENT_PATHS[:1] if change == "hosts" else [])


def test_ignored_source_stays_and_is_not_verified(machine):  # noqa: F811
    _add_agent(machine)
    machine.run("apply")
    machine.catalog["plugins"]["people"]["policy"] = "ignore"
    (machine.home / ALL_AGENT_PATHS[0]).write_text("mine")
    assert machine.run("apply") == 0
    assert _files(machine) == ALL_AGENT_PATHS
    assert (machine.home / ALL_AGENT_PATHS[0]).read_text() == "mine"
    assert machine.run("verify") == 0


@pytest.mark.parametrize("same", [True, False])
def test_existing_folder_is_adopted_only_when_its_content_is_the_same(machine, capsys, same):  # noqa: F811
    _add_agent(machine)
    file = machine.home / ALL_AGENT_PATHS[0]
    file.parent.mkdir(parents=True)
    file.write_text(AGENT if same else "mine")
    capsys.readouterr()
    assert machine.run("apply") == 0
    captured = capsys.readouterr()
    assert f"copy people to {file.parent}" not in captured.out.splitlines()
    assert ("not managed" in captured.err) is not same
    assert file.read_text() == (AGENT if same else "mine")
    del machine.catalog["plugins"]["people"]
    machine.run("apply")
    assert file.exists() is not same


def test_copy_that_you_changed_is_replaced_and_reported(machine, capsys):  # noqa: F811
    _add_agent(machine)
    machine.run("apply")
    file = machine.home / ALL_AGENT_PATHS[0]
    file.write_text("changed")
    assert machine.run("verify") == 1
    capsys.readouterr()
    assert machine.run("apply") == 0
    assert "was changed after the installation" in capsys.readouterr().err
    assert file.read_text() == AGENT


def test_interrupted_copy_is_finished_later(machine, monkeypatch):  # noqa: F811
    _add_agent(machine)

    def interrupt(*_):
        raise KeyboardInterrupt

    with monkeypatch.context() as context:
        context.setattr("ai_content.installer.publish", interrupt)
        with pytest.raises(KeyboardInterrupt):
            machine.run("apply")
    assert machine.run("verify") == 1
    assert machine.run("apply") == 0
    assert _files(machine) == ALL_AGENT_PATHS


def test_symlink_on_the_way_is_refused(machine, tmp_path, capsys):  # noqa: F811
    _add_agent(machine)
    outside = tmp_path / "outside"
    outside.mkdir()
    (machine.home / ".claude").mkdir(exist_ok=True)
    (machine.home / ".claude/agents").symlink_to(outside)
    assert machine.run("apply") == 1
    assert "refusing symlink" in capsys.readouterr().err
    assert list(outside.iterdir()) == []
    assert (machine.home / ALL_AGENT_PATHS[1]).is_file()


def test_failed_source_keeps_its_folders(machine):  # noqa: F811
    _add_agent(machine)
    _add_skill(machine, plugin=None)
    machine.run("apply")
    before = _files(machine)
    machine.catalog["plugins"]["people"]["sha256"] = "0" * 64
    del machine.catalog["plugins"]["pack"]
    assert machine.run("apply") == 1
    assert _files(machine) == before


def test_empty_catalog_and_skipped_host_remove_nothing(machine):  # noqa: F811
    _add_agent(machine)
    machine.run("apply")
    catalog = dict(machine.catalog)
    machine.catalog.update({"plugins": {}, "marketplaces": {}})
    machine.run("apply")
    assert _files(machine) == ALL_AGENT_PATHS
    machine.catalog = {**catalog, "plugins": {}}
    assert machine.run("apply", "--skip-host", "antigravity") == 0
    assert _files(machine) == ALL_AGENT_PATHS[3:]


def test_state_with_an_unknown_folder_stops_the_run(machine, capsys):  # noqa: F811
    _add_agent(machine)
    machine.run("apply")
    path = machine.home / ".local/state/dotfiles/ai-content.json"
    state = json.loads(path.read_text())
    for folder in ("Documents/x", ".claude/skills/..", ".claude/skills/"):
        path.write_text(json.dumps({**state, "folders": {folder: {}}}))
        assert machine.run("apply") == 1
        assert "unknown folder" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("no frontmatter", "no complete frontmatter"),
        ("---\nname: x\n", "no complete frontmatter"),
        ("---\nname: x\n---\n", "no description"),
        ("---\ndescription:  \n---\n", "empty description"),
        (f"---\ndescription: {'d' * 1025}\n---\n", "description has 1025 characters. Codex permits 1024"),
    ],
)
def test_agent_that_a_host_would_ignore_is_an_error(machine, capsys, content, message):  # noqa: F811
    _add_agent(machine, content)
    assert machine.run("apply") == 1
    assert message in capsys.readouterr().err
    assert _files(machine) == []


def test_agent_name_has_the_codex_limit(machine, capsys):  # noqa: F811
    for length, code in ((64, 0), (65, 1)):
        name = "n" * length
        _add(machine, "people", "agents", {f"{name}.md": AGENT}, {name: {"enabled": True}})
        assert machine.run("apply") == code
    assert "name has 65 characters. Codex permits 64" in capsys.readouterr().err


def test_two_sources_with_one_target_are_errors(machine, capsys):  # noqa: F811
    _add_agent(machine)
    _add(machine, "pack", "skills", {"skills/helper/SKILL.md": SKILL}, {"helper": {"enabled": True}}, hosts=["cursor"])
    assert machine.run("apply") == 1
    assert ".cursor/skills/helper has more than one source: pack, people" in capsys.readouterr().err
    assert _files(machine) == []


def test_skill_goes_into_an_authored_plugin(machine):  # noqa: F811
    _add_skill(machine, hosts=["claude", "cursor"])
    assert machine.run("apply") == 0
    for host in ("antigravity", "claude", "codex", "cursor"):
        skills = machine.output / host / "market/plugins/tool/skills"
        expected = ["a", "extra"] if host in ("claude", "cursor") else ["a"]
        assert sorted(path.name for path in skills.iterdir()) == expected
    script = machine.output / "claude/market/plugins/tool/skills/extra/run.sh"
    assert script.stat().st_mode & 0o111
    assert (script.parent / "SKILL.md").read_text() == SKILL
    assert _files(machine) == []


def test_plugin_of_only_upstream_skills_needs_no_folder(machine):  # noqa: F811
    _add_skill(machine, plugin="only")
    machine.catalog["authored_plugins"]["market"]["only"] = {"description": "d"}
    machine.run("lock")
    assert machine.run("apply") == 0
    assert sorted(machine.state("claude")["plugins"]) == ["only@market", "tool@market"]
    machine.catalog["plugins"]["pack"]["select"]["extra"]["enabled"] = False
    assert machine.run("apply") == 0
    assert sorted(machine.state("claude")["plugins"]) == ["tool@market"]


def test_authored_plugin_can_leave_out_an_upstream_skill(machine):  # noqa: F811
    _add_skill(machine)
    machine.catalog["authored_plugins"]["market"]["tool"] = {"skills": {"extra": "absent"}}
    assert machine.run("apply") == 0
    skills = machine.output / "claude/market/plugins/tool/skills"
    assert [path.name for path in skills.iterdir()] == ["a"]


def test_skill_source_that_fails_keeps_the_plugin(machine, capsys):  # noqa: F811
    _add_skill(machine)
    machine.run("apply")
    machine.catalog["plugins"]["pack"]["ref"] = "wrong"
    machine.write("tool", {"skills/a/SKILL.md": "two"})
    capsys.readouterr()
    assert machine.run("apply") == 1
    assert "plugin 'tool' needs pack, which failed" in capsys.readouterr().err
    assert (machine.output / "claude/market/plugins/tool/skills/extra/SKILL.md").is_file()
    assert "tool@market" in machine.state("claude")["plugins"]


def test_direct_skill_goes_to_each_host(machine):  # noqa: F811
    _add_skill(machine, plugin=None, hosts=["claude", "antigravity"])
    assert machine.run("apply") == 0
    assert _files(machine) == [
        ".claude/skills/extra/SKILL.md",
        ".claude/skills/extra/run.sh",
        ".gemini/antigravity-cli/skills/extra/SKILL.md",
        ".gemini/antigravity-cli/skills/extra/run.sh",
    ]


@pytest.mark.parametrize(
    ("files", "keys"),
    [
        ({"extra/SKILL.md": SKILL}, {"skills_root": "."}),
        ({"a/b/extra/SKILL.md": SKILL}, {"skills_root": "a/b"}),
        ({"docs/THE.md": SKILL}, {"skill_file": "docs/THE.md"}),
    ],
)
def test_location_of_a_skill(machine, files, keys):  # noqa: F811
    _add(machine, "pack", "skills", files, {"extra": {"enabled": True}}, hosts=["claude"], **keys)
    assert machine.run("apply") == 0
    assert _files(machine) == [".claude/skills/extra/SKILL.md"]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"select": {}}, "must name each skill"),
        ({"select": {"gone": {"enabled": True}}}, "no skill 'skills/gone'"),
        ({"select": {"extra": {"enabled": True, "plugin": "gone"}}}, "declare 'gone' in one table"),
        ({"select": {"extra": {"enabled": True, "policy": "ignore"}}}, "unknown keys policy"),
        ({"select": {"../x": {"enabled": True}}}, "invalid name"),
        ({"skills_root": "../x"}, "invalid path"),
        ({"skills_root": "/x"}, "invalid path"),
        ({"agents_root": "x"}, "unknown keys agents_root"),
        ({"skill_file": "x.md", "skills_root": "."}, "no skills_root"),
        ({"policy": "ignore"}, "set policy ignore on the authored plugins"),
        ({"kind": "agents"}, "unknown keys plugin"),
        ({"kind": "agents", "select": {"a/../b": {"enabled": True}}}, "invalid path"),
    ],
)
def test_declaration_that_is_not_valid(machine, capsys, change, message):  # noqa: F811
    _add_skill(machine)
    machine.catalog["plugins"]["pack"].update(change)
    assert machine.run("apply") == 1
    assert message in capsys.readouterr().err


def test_upstream_skill_with_the_name_of_an_authored_skill_is_an_error(machine, capsys):  # noqa: F811
    _add_skill(machine)
    machine.write("tool", {"skills/extra/SKILL.md": "own"})
    assert machine.run("apply") == 1
    assert "more than one source has the skill 'extra'" in capsys.readouterr().err


def test_lock_has_each_declared_skill_and_agent_and_nothing_else(machine):  # noqa: F811
    _add_skill(machine)
    assert list(_lock(machine, "pack")) == ["skills/extra/run.sh"]
    files = {"team/helper.md": AGENT, "team/off.md": "off", "team/other.md": AGENT}
    _add(machine, "people", "agents", files, {"team/helper": {"enabled": True}, "team/off": {"enabled": False}})
    assert {path: item["kind"] for path, item in _lock(machine, "people").items()} == {
        "team/helper.md": "agent",
        "team/off.md": "agent",
    }


def test_new_agent_needs_a_new_lock(machine, capsys):  # noqa: F811
    files = {"helper.md": AGENT, "other.md": AGENT}
    _add(machine, "people", "agents", files, {"helper": {"enabled": True}})
    machine.catalog["plugins"]["people"]["select"]["other"] = {"enabled": True}
    assert machine.run("apply") == 1
    assert "added other.md" in capsys.readouterr().err


def test_ignored_authored_plugin_keeps_its_upstream_skills(machine):  # noqa: F811
    _add_skill(machine)
    machine.run("apply")
    machine.catalog["authored_plugins"]["market"]["tool"] = {"policy": "ignore", "enabled": False}
    assert machine.run("apply") == 0
    assert (machine.output / "claude/market/plugins/tool/skills/extra/SKILL.md").is_file()


def test_lock_reads_a_skill_file_as_the_skill_that_a_host_gets(machine):  # noqa: F811
    text = "---\nname: extra\nallowed-tools: Bash\n---\n!`run`\n"
    _add(machine, "pack", "skills", {"docs/guide.md": text}, {"extra": {"enabled": True}}, skill_file="docs/guide.md")
    assert sorted(_lock(machine, "pack")) == ["SKILL.md#allowed-tools", "SKILL.md#commands"]


@pytest.mark.parametrize("path", [".claude-plugin/plugin.json", ".Claude-Plugin/plugin.json", "plugin.json"])
def test_skill_that_is_a_plugin_is_an_error(machine, capsys, path):  # noqa: F811
    files = {"skills/extra/SKILL.md": SKILL, f"skills/extra/{path}": "{}"}
    _add(machine, "pack", "skills", files, {"extra": {"enabled": False}})
    assert machine.run("apply") == 0
    machine.catalog["plugins"]["pack"]["select"]["extra"]["enabled"] = True
    assert machine.run("apply") == 1
    assert "'skills/extra' is a plugin and not only a skill" in capsys.readouterr().err
    assert _files(machine) == []


def test_other_working_folders_of_a_host_stay(machine):  # noqa: F811
    _add_agent(machine)
    files = [machine.home / ".claude" / name / "a/b/file" for name in (".staging", ".previous")]
    for file in files:
        file.parent.mkdir(parents=True)
        file.write_text("mine")
    machine.run("apply")
    machine.run("apply")
    assert [file.read_text() for file in files] == ["mine", "mine"]


def test_changed_folder_that_is_deleted_is_reported(machine, capsys):  # noqa: F811
    _add_agent(machine)
    machine.run("apply")
    (machine.home / ".claude/agents/people/mine.md").write_text("mine")
    del machine.catalog["plugins"]["people"]
    capsys.readouterr()
    assert machine.run("apply") == 0
    assert "agents/people was changed after the installation" in capsys.readouterr().err
