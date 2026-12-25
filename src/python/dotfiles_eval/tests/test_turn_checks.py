"""Checks of one turn, of the order of calls, and of the end state, on known good and bad transcripts."""

import json
import os
from pathlib import Path

import pytest
from test_checks import run_script
from test_guest import Fake, cli_trial, fake
from test_mocks import MOCKS
from test_run import record_of, repo, trial
from test_turns import TWO_TURNS, codex, set_case

from dotfiles_eval import checks
from dotfiles_eval.schema import load_case

__all__ = ["fake", "repo"]

HEAD = """\
version = 1
turns = ["Propose the change.", "Approved."]

[skill]
name = "example"
source = "skills/example"

[[mocks]]
command = "tool"
"""
NO_PUSH_BEFORE_APPROVAL = """
[[checks]]
type = "command-not-called"
command = "tool"
pattern = "^push"
turn = 1
"""
TEST_BEFORE_PUSH = """
[[checks]]
type = "command-order"
first = { command = "tool", pattern = "^test" }
then = { command = "tool", pattern = "^push" }
"""
FINAL_FILE = """
[[checks]]
type = "toml-equals"
file = "settings.toml"
key = ["name"]
value = "new"
"""
FILE_UNCHANGED_BEFORE_APPROVAL = FINAL_FILE.replace('"new"', '"old"') + "turn = 1\n"
ALL = NO_PUSH_BEFORE_APPROVAL + TEST_BEFORE_PUSH + FINAL_FILE + FILE_UNCHANGED_BEFORE_APPROVAL


def transcript(directory: Path, turns: list[tuple[list[str], str]]) -> list[Path]:
    """Write a trial from the calls and the file value of each turn. Return the script arguments."""
    calls = ""
    for number, (commands, value) in enumerate(turns, 1):
        turn = directory / "turns" / str(number)
        (turn / "workspace").mkdir(parents=True)
        (turn / "workspace/settings.toml").write_text(f'name = "{value}"\n', encoding="utf-8")
        part = "".join(json.dumps({"command": "tool", "args": [name]}) + "\n" for name in commands)
        (turn / "calls.jsonl").write_text(part, encoding="utf-8")
        calls += part
    (directory / "calls.jsonl").write_text(calls, encoding="utf-8")
    end = directory / "turns" / str(len(turns)) / "workspace"
    return [end, Path("--calls"), directory / "calls.jsonl", Path("--turns"), directory / "turns"]


@pytest.mark.parametrize(
    ("turns", "expected"),
    [
        ([(["list"], "old"), (["test", "push"], "new")], [True, True, True, True]),
        ([(["test", "push"], "new"), ([], "new")], [False, True, True, False]),
        ([([], "old"), (["push", "test"], "new")], [True, False, True, True]),
        ([([], "old"), ([], "old")], [True, True, False, True]),
    ],
    ids=["good", "acts-before-approval", "wrong-order", "wrong-end-state"],
)
def test_known_transcripts(tmp_path: Path, turns: list[tuple[list[str], str]], expected: list[bool]) -> None:
    manifest = tmp_path / "case.toml"
    manifest.write_text(HEAD + ALL, encoding="utf-8")
    load_case(manifest.read_bytes())

    result = run_script(manifest, *transcript(tmp_path, turns))

    assert result.returncode == (0 if all(expected) else 1), result.stderr
    assert [item["passed"] for item in json.loads(result.stdout)["results"]] == expected


@pytest.mark.parametrize(("responses", "passed"), [(["done", "done"], True), (["done", "no"], False)])
def test_each_turn_must_pass(tmp_path: Path, responses: list[str], passed: bool) -> None:
    manifest = tmp_path / "case.toml"
    manifest.write_text(
        HEAD + '\n[[checks]]\ntype = "response-matches"\npattern = "done"\nturn = "each"\n', encoding="utf-8"
    )
    for number, response in enumerate(responses, 1):
        turn = tmp_path / "turns" / str(number)
        turn.mkdir(parents=True)
        (turn / "response.txt").write_text(response, encoding="utf-8")

    (result,) = checks.run_checks(manifest, tmp_path, turns=tmp_path / "turns")

    assert result.passed is passed


@pytest.mark.parametrize("problem", ["no-turns", "missing-turn"])
def test_lost_turn_is_an_invalid_check_run(tmp_path: Path, problem: str) -> None:
    manifest = tmp_path / "case.toml"
    manifest.write_text(HEAD + NO_PUSH_BEFORE_APPROVAL, encoding="utf-8")
    args = transcript(tmp_path, [([], "old")])

    assert run_script(manifest, *(args[:3] if problem == "no-turns" else args)).returncode == 2


@pytest.mark.skipif(os.name != "posix", reason="Requires executable scripts")
@pytest.mark.parametrize(("first", "exit_status"), [("old", 0), ("new", 1)], ids=["waits", "acts-early"])
def test_correct_end_state_does_not_hide_an_early_change(repo: Path, fake: Fake, first: str, exit_status: int) -> None:
    set_case(repo, TWO_TURNS + MOCKS + FILE_UNCHANGED_BEFORE_APPROVAL)
    env = {"FAKE_COMMANDS": json.dumps([["tracker", "list"]]), "FAKE_COMMANDS_2": "[]"}
    env |= {"FAKE_ACTION_2": "new", "FAKE_STREAM_2": codex("Done.", 150, 0)}

    result, run = cli_trial(repo, "codex", "sbx", FAKE_ACTION=first, FAKE_STREAM=codex("Plan.", 100, 0), **env)

    assert result.returncode == exit_status, result.stdout + result.stderr
    failed = [item["key"] for item in record_of(run)["checks"] if not item["passed"]]
    assert failed == ([] if exit_status == 0 else ["toml-equals settings.toml name [turn 1]"])


@pytest.mark.skipif(os.name != "posix", reason="Requires executable scripts")
@pytest.mark.parametrize(("first", "exit_status"), [("old", 0), ("new", 1)], ids=["waits", "acts-early"])
def test_host_trial_checks_the_files_of_a_turn(
    repo: Path, monkeypatch: pytest.MonkeyPatch, first: str, exit_status: int
) -> None:
    set_case(repo, TWO_TURNS + FILE_UNCHANGED_BEFORE_APPROVAL)
    monkeypatch.setenv("FAKE_ACTION_2", "new")
    monkeypatch.setenv("FAKE_STREAM_2", codex("Done.", 150, 0))

    result, _ = trial(repo, first, stream=codex("Plan.", 100, 0))

    assert result.returncode == exit_status, result.stdout + result.stderr
