"""Comparison arms: the same case with another version of the skill, without it, or with no change."""

import json
import os
import subprocess
from pathlib import Path

import pytest
from test_claude_runner import RESULT
from test_guest import Fake, cli_trial, fake
from test_run import SKILL, ndjson, repo, run_cli

from dotfiles_eval.checks import Result
from dotfiles_eval.record import Outcome, Tokens, TrialRecord
from dotfiles_eval.report import TrialResult, exit_status, report

__all__ = ["fake", "repo"]

posix = pytest.mark.skipif(os.name != "posix", reason="Requires executable scripts")


def git(repo: Path, *args: str) -> str:
    options = ["-c", "user.name=test", "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false"]
    return subprocess.run(["git", "-C", repo, *options, *args], check=True, capture_output=True, text=True).stdout


def staged(repo: Path, *compare: str) -> dict[str, dict[str, str]]:
    """Stage the arms. Return the files of each arm by its directory."""
    options = [word for value in compare for word in ("--compare", value)]
    result = run_cli(repo, "--case", "group/example", "--stage-only", *options)
    assert result.exit_code == 0, result.output
    (run,) = (repo / ".scratch").iterdir()
    return {
        root.name if root != run else "candidate": {
            path.relative_to(root / "workspace").as_posix(): path.read_text()
            for path in (root / "workspace").rglob("*")
            if path.is_file()
        }
        for root in [run, *(run / "arms").glob("*")]
    }


def test_arms_differ_only_in_the_skill(repo: Path) -> None:
    baseline = git(repo, "rev-parse", "HEAD").strip()
    (repo / "skills/example/SKILL.md").write_text("# New text\n", encoding="utf-8")
    (repo / "evals/group/example/workspace/settings.toml").write_text('name = "older"\n', encoding="utf-8")
    git(repo, "commit", "-qam", "change", "--no-verify")

    arms = staged(repo, "without-skill", "same", baseline)

    skill = ".agents/skills/example/SKILL.md"
    assert {name: files.get(skill) for name, files in arms.items()} == {
        "candidate": "# New text\n",
        "same": "# New text\n",
        "without-skill": None,
        f"rev-{baseline[:12]}": SKILL,
    }
    assert {files["settings.toml"] for files in arms.values()} == {'name = "older"\n'}


@pytest.mark.parametrize("compare", [("HEAD",), ("same", "same"), ("no-such-revision",)])
def test_arm_that_cannot_show_a_difference_is_rejected(repo: Path, compare: tuple[str, ...]) -> None:
    options = [word for value in compare for word in ("--compare", value)]

    assert run_cli(repo, "--case", "group/example", "--stage-only", *options).exit_code != 0


@posix
@pytest.mark.parametrize(("runner", "guest"), [("codex", "sbx"), ("claude", "openshell")])
def test_each_arm_runs_in_its_own_guest(repo: Path, fake: Fake, runner: str, guest: str) -> None:
    env = {"FAKE_STREAM": ndjson(RESULT)} if runner == "claude" else {}

    result, run = cli_trial(repo, runner, guest, "--compare", "without-skill", **env)

    assert result.exit_code == 0, result.stdout + result.stderr
    assert len([call for call in fake.calls() if "create" in call]) == 2
    assert fake.guests() == []
    skill = "workspace/.agents/skills/example/SKILL.md"
    assert (run / "trials/1" / skill).exists()
    assert (run / "arms/without-skill/trials/1/workspace/settings.toml").exists()
    assert not (run / "arms/without-skill/trials/1" / skill).exists()
    assert json.loads((run / "provenance.json").read_text())["other_arms"]["without-skill"]["skill_revision"] is None


def trial(arm: str, number: int, passed: bool, output_tokens: int) -> TrialResult:
    checks = [Result("always", True), Result("sometimes", passed)]
    outcome = Outcome.PASS if passed else Outcome.FAIL
    tokens = Tokens(input_tokens=10, output_tokens=output_tokens)
    return TrialResult(arm, number, TrialRecord(arm=arm, outcome=outcome, checks=checks, tokens=tokens, turns=1))


def test_report_gives_changed_checks_and_medians() -> None:
    results = [
        *(trial("candidate", number, True, tokens) for number, tokens in ((1, 100), (2, 900), (3, 200))),
        *(trial("without-skill", number, number == 1, 50) for number in (1, 2, 3)),
    ]

    lines = report(results).splitlines()

    assert "  3 of 3 and 1 of 3: sometimes" in lines
    assert not any("always" in line for line in lines)
    assert next(line.split() for line in lines if line.startswith("candidate "))[4] == "200"
    assert exit_status(results) == 0, "a failure without the skill is not a failure of the candidate"


def test_runner_error_in_any_arm_makes_the_comparison_incomplete() -> None:
    broken = TrialResult("without-skill", 1, TrialRecord(arm="without-skill", error="usage limit"), failed_to_run=True)

    assert exit_status([trial("candidate", 1, True, 1), broken]) == 2
