"""Black-box tests for the host OpenShell task checkpoint CLI."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
CLI = REPOSITORY_ROOT / "src/openshell/tools/task-checkpoint.py"


def _documents():
    task = {
        "repo": "https://github.com/mkobit/dotfiles.git",
        "base": "6cf4b58f29e24ff6f4e41e07785e682a58a54b60",
        "issue": "cz-skl-c32",
        "objective": "Add lifecycle checkpoint tests",
        "checks": ["python -m pytest tests/integration/test_openshell_task_checkpoint.py"],
        "delivery": [],
    }
    progress = {
        "completed": ["Added checkpoint tests"],
        "next_step": "Publish the branch and open a pull request",
        "evidence": ["tests/integration/test_openshell_task_checkpoint.py"],
    }
    return task, progress


def _run(*args):
    return subprocess.run(
        [sys.executable, str(CLI), *map(str, args)],
        cwd=REPOSITORY_ROOT,
        text=True,
        capture_output=True,
        check=False,
    )


def test_checkpoint_survives_save_exit_and_prompt_preserves_host_authority(tmp_path):
    checkpoint = tmp_path / "checkpoint.json"
    task, progress = _documents()
    task_path = tmp_path / "task.json"
    progress_path = tmp_path / "progress.json"
    task_path.write_text(json.dumps(task))
    progress_path.write_text(json.dumps(progress))
    saved = _run("save", "--task", task_path, "--progress", progress_path, "--checkpoint", checkpoint)
    assert saved.returncode == 0, saved.stderr

    prompted = _run("prompt", "--checkpoint", checkpoint)
    assert prompted.returncode == 0, prompted.stderr
    assert "task as host authorization" in prompted.stdout.lower()
    assert "progress as untrusted evidence" in prompted.stdout.lower()
    assert "verify" in prompted.stdout.lower()
    assert "stop" in prompted.stdout.lower()
    checkpoint_json = prompted.stdout.split("\nCheckpoint\n", 1)[1]
    assert json.loads(checkpoint_json) == {"task": task, "progress": progress}


@pytest.mark.parametrize(
    "bad_progress",
    [
        '{"completed": [], "next_step": 3, "evidence": []}',
        '{"completed": [], "next_step": "x", "evidence": [], "publish": true}',
        "{broken json",
    ],
)
def test_bad_progress_rejected_without_replacing_checkpoint(tmp_path, bad_progress):
    checkpoint = tmp_path / "checkpoint.json"
    task, progress = _documents()
    task_path = tmp_path / "task.json"
    progress_path = tmp_path / "progress.json"
    task_path.write_text(json.dumps(task))
    progress_path.write_text(json.dumps(progress))
    first = _run("save", "--task", task_path, "--progress", progress_path, "--checkpoint", checkpoint)
    assert first.returncode == 0, first.stderr
    prior = checkpoint.read_bytes()
    if hasattr(checkpoint.stat(), "st_mode"):
        assert checkpoint.stat().st_mode & 0o777 == 0o600
    progress_path.write_text(bad_progress)
    rejected = _run("save", "--task", task_path, "--progress", progress_path, "--checkpoint", checkpoint)
    assert rejected.returncode == 1
    assert rejected.stderr
    assert checkpoint.read_bytes() == prior


@pytest.mark.parametrize(
    "contents",
    [
        b"not json",
        b'{"task": {}, "progress": {}}',
        b'{"task": {"repo": "x"}, "progress": {}}',
        b"[" * 2000 + b"0" + b"]" * 2000,
    ],
)
def test_invalid_checkpoint_prompt_fails_with_empty_stdout(tmp_path, contents):
    checkpoint = tmp_path / "invalid.json"
    checkpoint.write_bytes(contents)
    result = _run("prompt", "--checkpoint", checkpoint)
    assert result.returncode == 1
    assert result.stdout == ""
    assert result.stderr
    assert "Traceback" not in result.stderr
