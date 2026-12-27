"""A case can stage alternative skills, and the record names each staged skill that loaded."""

import json
import os
from pathlib import Path

import pytest
from test_arms import git, staged
from test_claude_runner import RESULT, SKILL_CALL, call
from test_guest import Fake, cli_trial, fake
from test_run import CASE, SKILL, SKILL_PATH, TURN, agy_step, command, ndjson, record_of, repo, run_cli

from dotfiles_eval.record import StagedSkill, TrialRecord, TurnRecord
from dotfiles_eval.runner import agy, claude_events, codex_events
from dotfiles_eval.schema import load_case

__all__ = ["fake", "repo"]

OTHER = "# Other skill\n\nWrite the greeting into the notes file.\n"
OTHER_PATH = ".agents/skills/other/SKILL.md"
ALTERNATIVE = """
[[alternatives]]
name = "other"
source = "skills/other"
"""


@pytest.fixture
def with_alternative(repo: Path) -> Path:
    (repo / "skills/other").mkdir()
    (repo / "skills/other/SKILL.md").write_text(OTHER, encoding="utf-8")
    (repo / "evals/group/example/case.toml").write_text(CASE + ALTERNATIVE, encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "alternative", "--no-verify")
    return repo


@pytest.fixture
def skills(tmp_path: Path) -> StagedSkill:
    for path, text in ((SKILL_PATH, SKILL), (OTHER_PATH, OTHER)):
        (tmp_path / path).parent.mkdir(parents=True)
        (tmp_path / path).write_text(text, encoding="utf-8")
    return StagedSkill.load(tmp_path, "example", ["other"])


def test_each_arm_has_the_alternative(with_alternative: Path) -> None:
    arms = staged(with_alternative, "without-skill")

    assert {name: (SKILL_PATH in files, files.get(OTHER_PATH)) for name, files in arms.items()} == {
        "candidate": (True, OTHER),
        "without-skill": (False, OTHER),
    }


def test_alternative_that_is_not_in_the_revision_is_rejected(repo: Path) -> None:
    (repo / "evals/group/example/case.toml").write_text(CASE + ALTERNATIVE, encoding="utf-8")
    git(repo, "commit", "-qam", "no source", "--no-verify")

    result = run_cli(repo, "--case", "group/example", "--stage-only")

    assert result.exit_code != 0
    assert "skills/other/SKILL.md" in str(result.exception)


@pytest.mark.parametrize("extra", [ALTERNATIVE.replace("other", "example"), ALTERNATIVE * 2], ids=["target", "twice"])
def test_two_skills_with_one_name_are_rejected(extra: str) -> None:
    with pytest.raises(ValueError, match="different names"):
        load_case((CASE + extra).encode())


@pytest.mark.parametrize(
    ("read", "loaded"),
    [([OTHER_PATH], ["other"]), ([SKILL_PATH, OTHER_PATH], ["example", "other"])],
    ids=["alternative", "both"],
)
@pytest.mark.parametrize("runner", ["codex", "claude", "agy"])
def test_record_names_each_skill_that_loaded(
    skills: StagedSkill, runner: str, read: list[str], loaded: list[str]
) -> None:
    text = {SKILL_PATH: SKILL, OTHER_PATH: OTHER}
    record = TurnRecord()

    if runner == "codex":
        events = [event for number, path in enumerate(read) for event in command(number * 2, f"cat {path}", text[path])]
        codex_events.read_stream(ndjson(*events, TURN).encode(), skills, record)
    elif runner == "claude":
        results = [event for n, path in enumerate(read) for event in call(n, "Read", {"file_path": path}, text[path])]
        claude_events.read_stream(ndjson(*results, RESULT).encode(), skills, record)
    else:
        other = agy_step(9, "DONE", "run_command", {"CommandLine": "ls"}, "Command exited with code 0.")
        steps = [agy_step(n, "DONE", "read_file", {"Path": f"/w/{p}"}, "3 lines, 60 bytes") for n, p in enumerate(read)]
        agy.fill_record(ndjson(*steps, other).encode(), skills, record)

    assert (record.skill_read, record.skills_loaded) == (SKILL_PATH in read, loaded)


@pytest.mark.parametrize(
    ("turns", "loaded"),
    [([["other"], ["example", "other"]], ["other", "example"]), ([[], None], None), ([["other"], None], ["other"])],
    ids=["both-known", "nothing-seen-and-unknown", "seen-and-unknown"],
)
def test_trial_has_the_skills_of_all_turns(turns: list[list[str] | None], loaded: list[str] | None) -> None:
    record = TrialRecord()
    for names in turns:
        record.add_turn(TurnRecord(skills_loaded=names))

    assert record.skills_loaded == loaded


@pytest.mark.skipif(os.name != "posix", reason="Requires executable scripts")
def test_claude_profile_has_the_alternative(with_alternative: Path, fake: Fake) -> None:
    events = [*SKILL_CALL, *call(2, "Skill", {"skill": "other"}, "Launching skill: other")]

    result, run = cli_trial(with_alternative, "claude", "openshell", FAKE_STREAM=ndjson(*events, RESULT))

    assert result.exit_code == 0, result.stdout + result.stderr
    assert record_of(run)["skills_loaded"] == ["example", "other"]
    links = [words for words in fake.calls() if any(word.endswith("/skills/other") for word in words)]
    assert links, json.dumps(fake.calls())


def test_mise_writing_selection_cases_stage_alternatives(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parents[4]
    selection_dir = (
        repo_root
        / "src/chezmoi/dot_local/share/dotfiles-ai/exact_authored/exact_dotfiles"
        / "exact_code-writing/exact_skills/.evals/mise-writing/selection"
    )
    manifests = sorted(selection_dir.glob("*/case.toml"))
    assert len(manifests) == 6

    for manifest in manifests:
        case = load_case(manifest.read_bytes())
        assert case.skill.name == "mise-writing"
        assert case.alternatives, f"{manifest.parent.name} has no alternative skills"

        workspace = tmp_path / manifest.parent.name
        for skill in (case.skill, *case.alternatives):
            source_skill = repo_root / skill.source / "SKILL.md"
            assert source_skill.is_file(), f"missing {source_skill}"
            target = workspace / ".agents/skills" / skill.name / "SKILL.md"
            target.parent.mkdir(parents=True)
            target.write_text(source_skill.read_text(encoding="utf-8"), encoding="utf-8")

        staged_skill = StagedSkill.load(workspace, case.skill.name, [alt.name for alt in case.alternatives])
        assert staged_skill.present
        assert [alt.name for alt in staged_skill.alternatives] == [alt.name for alt in case.alternatives]
        assert all(alt.present for alt in staged_skill.alternatives)
