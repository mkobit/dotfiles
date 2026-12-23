import os
import subprocess
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
DETECT_SCRIPT = REPO_ROOT / ".github" / "scripts" / "ci-detect-changes.sh"
CI_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "ci.yml"


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


def _init_repo_with_pr(tmp_path: Path, pr_files: list[str]) -> tuple[Path, str, str]:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.name", "Test User")
    _git(repo, "config", "user.email", "test@example.com")

    (repo / "README.md").write_text("# Base\n", encoding="utf-8")
    _git(repo, "add", "README.md")
    _git(repo, "commit", "-m", "Initial commit")
    base_sha = _git(repo, "rev-parse", "HEAD")

    _git(repo, "checkout", "-b", "feature")
    for rel_path in pr_files:
        file_path = repo / rel_path
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_text(f"updated {rel_path}\n", encoding="utf-8")
    if pr_files:
        _git(repo, "add", "-A")
        _git(repo, "commit", "-m", "PR change")
    head_sha = _git(repo, "rev-parse", "HEAD")
    return repo, base_sha, head_sha


def _run_detect(
    repo: Path,
    tmp_path: Path,
    *,
    event_name: str,
    base_sha: str = "",
    head_sha: str = "",
) -> tuple[subprocess.CompletedProcess[str], str]:
    output_file = tmp_path / "github_output"
    env = {
        **os.environ,
        "EVENT_NAME": event_name,
        "BASE_SHA": base_sha,
        "HEAD_SHA": head_sha,
        "GITHUB_OUTPUT": str(output_file),
    }
    result = subprocess.run(
        [str(DETECT_SCRIPT)],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    output_lines = output_file.read_text(encoding="utf-8").splitlines() if output_file.exists() else []
    outputs = dict(line.split("=", 1) for line in output_lines if "=" in line)
    return result, outputs.get("integration", "")


@pytest.mark.parametrize(
    "paths",
    [
        ["AGENTS.md"],
        ["README.md"],
        ["src/chezmoi/AGENTS.md"],
        ["src/ai/AGENTS.md"],
        ["src/ai/README.md"],
        ["docs/chezmoi-authoring.md"],
        ["docs/designs/example.md", "AGENTS.md", "tests/integration/AGENTS.md"],
        [".github/workflows/README.md", "src/python/skill_filter/README.md"],
    ],
)
def test_skips_integration_for_non_deployed_doc_changes(tmp_path: Path, paths: list[str]) -> None:
    repo, base_sha, head_sha = _init_repo_with_pr(tmp_path, paths)
    result, integration = _run_detect(repo, tmp_path, event_name="pull_request", base_sha=base_sha, head_sha=head_sha)
    assert result.returncode == 0, result.stderr
    assert integration == "false"


@pytest.mark.parametrize(
    "paths",
    [
        ["docs/openshell-bootstrap.md"],
        ["AGENTS.md", "docs/openshell-bootstrap.md"],
        ["src/chezmoi/dot_codex/AGENTS.md.tmpl"],
        ["src/chezmoi/dot_codex/AGENTS.md"],
        ["src/chezmoi/dot_local/share/gh-managed/README.md"],
        ["src/chezmoi/dot_local/share/dotfiles-ai/exact_authored/exact_dotfiles/exact_beads-workflows/README.md"],
        ["src/chezmoi/dot_claude/CLAUDE.md"],
        ["src/chezmoi/.chezmoi.toml.tmpl"],
        ["AGENTS.md", "src/python/skill_filter/main.py"],
        [".github/workflows/ci.yml"],
        ["tests/integration/test_ci_change_detection.py"],
    ],
)
def test_runs_integration_for_deployed_or_tested_changes(tmp_path: Path, paths: list[str]) -> None:
    repo, base_sha, head_sha = _init_repo_with_pr(tmp_path, paths)
    result, integration = _run_detect(repo, tmp_path, event_name="pull_request", base_sha=base_sha, head_sha=head_sha)
    assert result.returncode == 0, result.stderr
    assert integration == "true"


@pytest.mark.parametrize("event_name", ["push", "workflow_dispatch"])
def test_always_runs_integration_on_push_and_workflow_dispatch(tmp_path: Path, event_name: str) -> None:
    repo, base_sha, head_sha = _init_repo_with_pr(tmp_path, ["AGENTS.md"])
    result, integration = _run_detect(repo, tmp_path, event_name=event_name, base_sha=base_sha, head_sha=head_sha)
    assert result.returncode == 0, result.stderr
    assert integration == "true"


def test_defaults_to_running_integration_when_diff_fails_or_is_empty(tmp_path: Path) -> None:
    repo, base_sha, head_sha = _init_repo_with_pr(tmp_path, [])
    result_empty, integration_empty = _run_detect(
        repo, tmp_path, event_name="pull_request", base_sha=base_sha, head_sha=head_sha
    )
    assert result_empty.returncode == 0, result_empty.stderr
    assert integration_empty == "true"

    result_bad_ref, integration_bad_ref = _run_detect(
        repo, tmp_path, event_name="pull_request", base_sha="0" * 40, head_sha=head_sha
    )
    assert result_bad_ref.returncode == 0, result_bad_ref.stderr
    assert integration_bad_ref == "true"


def test_ci_workflow_gates_integration_on_changes_job() -> None:
    workflow = yaml.safe_load(CI_WORKFLOW.read_text(encoding="utf-8"))
    on_config = workflow.get("on", workflow.get(True))
    assert "paths-ignore" not in on_config.get("pull_request", {})
    assert "paths-ignore" not in on_config.get("push", {})

    changes_job = workflow["jobs"]["changes"]
    assert changes_job["outputs"]["integration"] == "${{ steps.filter.outputs.integration }}"

    integration_job = workflow["jobs"]["integration"]
    assert integration_job["needs"] == ["changes"]
    assert integration_job["if"] == "needs.changes.outputs.integration == 'true'"
