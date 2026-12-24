import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from inspect_ai.log import list_eval_logs, read_eval_log

from dotfiles_eval import checks

CASE = """\
version = 1
prompt = "Update the workspace."

[skill]
name = "example"
source = "skills/example"

[[checks]]
type = "toml-equals"
file = "settings.toml"
key = ["name"]
value = "new"

[[checks]]
type = "response-matches"
pattern = "done"
"""
# Grader code in the case revision. The run fails loudly if it uses this code.
REVISION_GRADER = 'raise SystemExit("revision grader ran")\n'
FAKE_CODEX = f"""\
#!{sys.executable}
import json, os, shutil, sys
from pathlib import Path

if sys.argv[1:] == ["--version"]:
    print("codex-cli 1.0.0")
    raise SystemExit(0)
action = os.environ["FAKE_CODEX_ACTION"]
if action == "remove-workspace":
    shutil.rmtree(Path.cwd())
else:
    Path("settings.toml").write_text(f'name = "{{action}}"', encoding="utf-8")
    Path("../response.txt").write_text("Done.", encoding="utf-8")
"""


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    files = {
        "evals/group/example/case.toml": CASE,
        "evals/group/example/grade.py": REVISION_GRADER,
        "evals/group/example/workspace/settings.toml": 'name = "old"\n',
        "skills/example/SKILL.md": "# Example\n",
        "src/chezmoi/.chezmoidata/bin/codex.toml": '[bin.codex]\nversion = "1.0.0"\n',
        "src/python/dotfiles_eval/dotfiles_eval/checks.py": REVISION_GRADER,
        "src/python/dotfiles_eval/dotfiles_eval/grading.py": REVISION_GRADER,
    }
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    git = ["git", "-C", str(root), "-c", "user.name=test", "-c", "user.email=test@example.invalid"]
    subprocess.run([*git, "init", "--quiet"], check=True)
    subprocess.run([*git, "add", "."], check=True)
    subprocess.run([*git, "-c", "commit.gpgsign=false", "commit", "--quiet", "--no-verify", "-m", "case"], check=True)
    return root


def trial(repo: Path, action: str) -> tuple[subprocess.CompletedProcess[str], Path]:
    bin_dir = repo.parent / "bin"
    bin_dir.mkdir()
    codex = bin_dir / "codex"
    codex.write_text(FAKE_CODEX, encoding="utf-8")
    codex.chmod(0o755)
    env = os.environ | {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "FAKE_CODEX_ACTION": action}
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "from dotfiles_eval.main import entrypoint; entrypoint()",
            "--runner",
            "codex",
            "--case",
            "group/example",
        ],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    (run,) = (repo / ".scratch").glob("skill-eval.*")
    return result, run


@pytest.mark.skipif(os.name != "posix", reason="Requires an executable script")
@pytest.mark.parametrize(("action", "exit_status"), [("new", 0), ("other", 1)])
def test_trial_records_the_same_results_as_the_script(repo: Path, action: str, exit_status: int) -> None:
    result, run = trial(repo, action)

    assert result.returncode == exit_status, result.stdout + result.stderr
    script = subprocess.run(
        [sys.executable, checks.__file__, run / "case.toml", run / "workspace", run / "response.txt"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert script.returncode == exit_status, script.stderr
    expected = {item["key"]: "C" if item["passed"] else "I" for item in json.loads(script.stdout)["results"]}
    (log,) = list_eval_logs(str(run / "logs"))
    samples = read_eval_log(log).samples
    assert samples is not None
    scores = samples[0].scores
    assert scores is not None
    score = scores["workspace_checks"]
    assert score.value == expected
    assert list(expected) == ["toml-equals settings.toml name", "response-matches 'done'"]
    assert score.explanation is not None
    assert all(key in score.explanation for key in expected)

    provenance = json.loads((run / "provenance.json").read_text(encoding="utf-8"))
    assert provenance["check_engine"] == {
        "version": checks.ENGINE_VERSION,
        "sha256": hashlib.sha256(Path(checks.__file__).read_bytes()).hexdigest(),
    }
    assert not list(run.rglob("*.py"))


@pytest.mark.skipif(os.name != "posix", reason="Requires an executable script")
def test_invalid_check_run_is_a_runner_error(repo: Path) -> None:
    result, _ = trial(repo, "remove-workspace")

    assert result.returncode == 2, result.stdout + result.stderr
    assert "InvalidCheckRunError" in result.stdout + result.stderr
