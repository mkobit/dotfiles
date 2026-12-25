"""Repeated trials: one workspace for each trial, and runner errors apart from failed checks."""

import os
from collections import Counter
from collections.abc import Callable
from pathlib import Path

import pytest
from test_guest import Fake, codex_trial, fake, staged_run
from test_run import sample_of

from dotfiles_eval.record import TrialRecord
from dotfiles_eval.runner import Arm, evaluate_task
from dotfiles_eval.runner.turn import Turn

__all__ = ["fake"]


def run_trials(run: Path, act: Callable[[str, int], str], *, trials: int, retries: int = 0) -> tuple[int, Counter[str]]:
    """Run a fake agent on the host. `act` gets the trial and its attempt, and returns the new name or raises."""
    attempts: Counter[str] = Counter()

    def execute(turn: Turn, record: TrialRecord) -> None:
        trial = turn.trial_dir.name.split("-")[0]
        attempts[trial] += 1
        settings = turn.workspace / "settings.toml"
        assert settings.read_text(encoding="utf-8") == 'name = "old"\n', "a trial must start from the staged files"
        settings.write_text(f'name = "{act(trial, attempts[trial])}"\n', encoding="utf-8")
        record.final_response = "Done."
        (turn.trial_dir / "response.txt").write_text("Done.", encoding="utf-8")

    code = evaluate_task(
        run,
        "group/example",
        "rev",
        [Arm("candidate", run, execute)],
        runner_name="test",
        trials=trials,
        retries=retries,
    )
    return code, attempts


def test_each_trial_has_its_own_files_and_a_failed_check_has_no_retry(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run = staged_run(tmp_path)

    code, attempts = run_trials(run, lambda trial, _: "wrong" if trial == "2" else "new", trials=3, retries=2)

    assert code == 1
    assert attempts == {"1": 1, "2": 1, "3": 1}
    names = {path.name: (path / "workspace/settings.toml").read_text() for path in (run / "trials").iterdir()}
    assert names == {"1": 'name = "new"\n', "2": 'name = "wrong"\n', "3": 'name = "new"\n'}
    output = capsys.readouterr().out
    assert "passed: 2 of 3" in output
    assert "2 of 3: toml-equals settings.toml name" in output


def test_retry_after_a_runner_error_starts_from_the_staged_files(tmp_path: Path) -> None:
    run = staged_run(tmp_path)

    def act(trial: str, attempt: int) -> str:
        if attempt == 1:
            raise RuntimeError("usage limit")
        return "new"

    code, attempts = run_trials(run, act, trials=1, retries=1)

    assert (code, attempts["1"]) == (0, 2)
    assert len(sample_of(run).error_retries or []) == 1
    assert len(list((run / "trials").iterdir())) == 2, "the files of the failed attempt stay"


def test_runner_error_is_not_a_failed_trial(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    def act(trial: str, attempt: int) -> str:
        if trial == "2":
            raise RuntimeError("usage limit")
        return "new"

    code, attempts = run_trials(staged_run(tmp_path), act, trials=3, retries=1)

    assert (code, attempts["2"]) == (2, 2)
    captured = capsys.readouterr()
    assert "passed: 2 of 2" in captured.out
    assert "runner errors: 1" in captured.out
    assert "usage limit" in captured.err


@pytest.mark.skipif(os.name != "posix", reason="Requires executable scripts")
def test_each_guest_trial_gets_its_own_guest(tmp_path: Path, fake: Fake) -> None:
    run = staged_run(tmp_path)

    assert codex_trial(run, trials=2) == 0

    created = [call[call.index("--name") + 1] for call in fake.calls() if "create" in call]
    assert len(set(created)) == 2
    assert fake.guests() == []
    assert all((run / "trials" / number / "sbx-policy-log.json").exists() for number in ("1", "2"))
