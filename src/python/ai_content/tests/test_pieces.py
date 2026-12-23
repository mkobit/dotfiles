"""Test upstream skills and agents through the command line, with archives and a temporary home."""

import pytest
from workspace import HOSTS

ALL_AGENT_PATHS = [
    ".claude/agents/people/helper.md",
    ".codex/agents/people/helper.toml",
    ".cursor/skills/helper/SKILL.md",
    ".gemini/antigravity-cli/skills/helper/SKILL.md",
]
AGENT = '---\nname: The Helper\ndescription: Helps "you": fast\ntools: Bash\n---\n\nDo it.\n\tC:\\x\n'
SKILL = "---\nname: extra\ndescription: d\n---\ntext\n"


def _add(machine, name, kind, files, select, **keys):
    machine.add(name, files, **{"kind": kind, "select": select, "hosts": HOSTS, **keys})
    for path in files:
        if path.endswith(".sh"):
            (machine.sources / name / path).chmod(0o755)


def _add_agent(machine, content=AGENT, **keys):
    _add(machine, "people", "agents", {"team/helper.md": content}, {"team/helper": {"enabled": True}}, **keys)


def _add_skill(machine, plugin="tool", **selection):
    machine.catalog["authored_plugins"] = {"market": {"tool": {}}}
    target = {"plugin": plugin} if plugin else {}
    files = {"skills/extra/SKILL.md": SKILL, "skills/extra/run.sh": "#!/bin/sh\n", "other/secret.sh": "x"}
    _add(machine, "pack", "skills", files, {"extra": {"enabled": True, **target, **selection}})


def _files(machine):
    folders = [".claude/agents", ".claude/skills", ".codex/agents", ".codex/skills", ".cursor/skills"]
    folders.append(".gemini/antigravity-cli/skills")
    return sorted(
        path.relative_to(machine.home).as_posix()
        for folder in folders
        for path in (machine.home / folder).rglob("*")
        if path.is_file()
    )


def test_agent_gets_the_format_of_each_host(machine):
    _add_agent(machine)
    assert machine.run("apply") == 0
    assert _files(machine) == ALL_AGENT_PATHS
    texts = [(machine.home / path).read_text() for path in ALL_AGENT_PATHS]
    skill = '---\nname: helper\ndescription: Helps "you": fast\n---\n\nDo it.\n\tC:\\x\n'
    role = 'name = "helper"\ndescription = "Helps \\"you\\": fast"\ndeveloper_instructions = "Do it.\\n\\tC:\\\\x"\n'
    assert texts == [AGENT, role, skill, skill]


def test_second_apply_changes_nothing(machine, capsys):
    _add_agent(machine)
    _add_skill(machine, plugin=None)
    machine.run("apply")
    machine.calls()
    capsys.readouterr()
    assert machine.run("apply") == 0
    assert capsys.readouterr().out == ""
    assert machine.calls() == []


def test_plan_writes_nothing(machine, capsys):
    _add_agent(machine)
    capsys.readouterr()
    assert machine.run("plan") == 0
    assert f"write {machine.home}/.claude/agents/people" in capsys.readouterr().out.splitlines()
    assert _files(machine) == []
    assert not (machine.home / ".local/state").exists()


def test_agent_that_is_not_enabled_is_removed(machine):
    _add_agent(machine)
    machine.run("apply")
    mine = machine.home / ".cursor/skills/mine/SKILL.md"
    mine.parent.mkdir()
    mine.write_text("mine")
    machine.catalog["plugins"]["people"]["select"]["team/helper"]["enabled"] = False
    assert machine.run("apply") == 0
    assert _files(machine) == [".cursor/skills/mine/SKILL.md"]
    assert not (machine.home / ".claude/agents/people").exists()


@pytest.mark.parametrize("change", ["undeclared", "none", "hosts"])
def test_source_that_is_deselected_is_removed(machine, change):
    _add_agent(machine)
    machine.run("apply")
    plugins = machine.catalog["plugins"]
    if change == "undeclared":
        del plugins["people"]
    elif change == "none":
        plugins["people"]["installation_method"] = "none"
    else:
        plugins["people"]["hosts"] = ["claude"]
    assert machine.run("apply") == 0
    assert _files(machine) == (ALL_AGENT_PATHS[:1] if change == "hosts" else [])


def test_interrupted_copy_is_finished_later(machine, monkeypatch):
    _add_agent(machine)

    def interrupt(*_, **__):
        raise KeyboardInterrupt

    with monkeypatch.context() as context:
        context.setattr("ai_content.installer.publish", interrupt)
        with pytest.raises(KeyboardInterrupt):
            machine.run("apply")
    assert machine.run("apply") == 0
    assert _files(machine) == ALL_AGENT_PATHS


def test_symlink_on_the_way_is_refused(machine, tmp_path, capsys):
    _add_agent(machine)
    outside = tmp_path / "outside"
    outside.mkdir()
    (machine.home / ".claude").mkdir(exist_ok=True)
    (machine.home / ".claude/agents").symlink_to(outside)
    assert machine.run("apply") == 1
    assert "refusing symlink" in capsys.readouterr().err
    assert list(outside.iterdir()) == []
    assert (machine.home / ALL_AGENT_PATHS[1]).is_file()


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
def test_agent_that_a_host_would_ignore_is_an_error(machine, capsys, content, message):
    _add_agent(machine, content)
    assert machine.run("apply") == 1
    assert message in capsys.readouterr().err
    assert _files(machine) == []


def test_agent_name_has_the_codex_limit(machine, capsys):
    for length, code in ((64, 0), (65, 1)):
        name = "n" * length
        _add(machine, "people", "agents", {f"{name}.md": AGENT}, {name: {"enabled": True}})
        assert machine.run("apply") == code
    assert "name has 65 characters. Codex permits 64" in capsys.readouterr().err


def test_two_sources_with_one_target_are_errors(machine, capsys):
    _add_agent(machine)
    _add(machine, "pack", "skills", {"skills/helper/SKILL.md": SKILL}, {"helper": {"enabled": True}}, hosts=["cursor"])
    assert machine.run("apply") == 1
    assert (
        ".cursor/skills/helper has more than one source: ai.plugins.pack, ai.plugins.people" in capsys.readouterr().err
    )
    assert _files(machine) == []


def test_skill_goes_into_an_authored_plugin(machine):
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


def test_plugin_of_only_upstream_skills_needs_no_folder(machine):
    _add_skill(machine, plugin="only")
    machine.catalog["authored_plugins"]["market"]["only"] = {"description": "d"}
    assert machine.run("apply") == 0
    assert sorted(machine.state("claude")["plugins"]) == ["only@market", "tool@market"]
    machine.catalog["plugins"]["pack"]["select"]["extra"]["enabled"] = False
    assert machine.run("apply") == 0
    assert sorted(machine.state("claude")["plugins"]) == ["tool@market"]


def test_authored_plugin_can_leave_out_an_upstream_skill(machine):
    _add_skill(machine)
    machine.catalog["authored_plugins"]["market"]["tool"] = {"skills": {"extra": "absent"}}
    assert machine.run("apply") == 0
    skills = machine.output / "claude/market/plugins/tool/skills"
    assert [path.name for path in skills.iterdir()] == ["a"]


def test_direct_skill_goes_to_each_host(machine):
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
def test_location_of_a_skill(machine, files, keys):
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
        ({"policy": "ignore"}, "unknown keys policy"),
        ({"kind": "agents"}, "unknown keys plugin"),
        ({"kind": "agents", "select": {"a/../b": {"enabled": True}}}, "invalid path"),
    ],
)
def test_declaration_that_is_not_valid(machine, capsys, change, message):
    _add_skill(machine)
    machine.catalog["plugins"]["pack"].update(change)
    assert machine.run("apply") == 1
    assert message in capsys.readouterr().err


def test_upstream_skill_with_the_name_of_an_authored_skill_is_an_error(machine, capsys):
    _add_skill(machine)
    machine.write({"tool/skills/extra/SKILL.md": "own"})
    assert machine.run("apply") == 1
    assert "more than one source has the skill 'extra'" in capsys.readouterr().err


@pytest.mark.parametrize("path", [".claude-plugin/plugin.json", ".Claude-Plugin/plugin.json", "plugin.json"])
def test_skill_that_is_a_plugin_is_an_error(machine, capsys, path):
    files = {"skills/extra/SKILL.md": SKILL, f"skills/extra/{path}": "{}"}
    _add(machine, "pack", "skills", files, {"extra": {"enabled": False}})
    assert machine.run("apply") == 0
    machine.catalog["plugins"]["pack"]["select"]["extra"]["enabled"] = True
    assert machine.run("apply") == 1
    assert "'skills/extra' is a plugin and not only a skill" in capsys.readouterr().err
    assert _files(machine) == []


def test_other_working_folders_of_a_host_stay(machine):
    _add_agent(machine)
    files = [machine.home / ".claude" / name / "a/b/file" for name in (".staging", ".previous")]
    for file in files:
        file.parent.mkdir(parents=True)
        file.write_text("mine")
    machine.run("apply")
    machine.run("apply")
    assert [file.read_text() for file in files] == ["mine", "mine"]


def test_declared_folder_replaces_a_folder_with_the_same_name(machine):
    _add_agent(machine)
    file = machine.home / ALL_AGENT_PATHS[0]
    file.parent.mkdir(parents=True)
    file.write_text("mine")
    file.with_name("other.md").write_text("mine")
    assert machine.run("apply") == 0
    assert file.read_text() == AGENT
    assert not file.with_name("other.md").exists()


def test_skipped_host_keeps_its_folders(machine):
    _add_agent(machine)
    machine.run("apply")
    del machine.catalog["plugins"]["people"]
    assert machine.run("apply", "--skip-host", "antigravity") == 0
    assert _files(machine) == ALL_AGENT_PATHS[3:]
