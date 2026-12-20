import os
import subprocess
import sys
from pathlib import Path

import pytest

CI_CHEZMOI_SCRIPT = Path(__file__).resolve().parent.parent.parent / ".github" / "scripts" / "ci-chezmoi-apply.sh"


def test_mise_cache_key_is_shared_and_tracks_tool_inputs():
    workflow = (Path.cwd() / ".github/workflows/ci.yml").read_text()
    step = workflow.split("      - name: Restore mise data\n", 1)[1].split("\n      - name:", 1)[0]
    expected_key = (
        "key: mise-data-v1-${{ runner.os }}-${{ runner.arch }}-"
        "${{ hashFiles('.mise/mise.lock', 'src/chezmoi/.chezmoidata/bin/mise.toml', "
        "'src/chezmoi/.chezmoi.toml.tmpl') }}"
    )
    assert expected_key in step
    prefix = "mise-data-v1-${{ runner.os }}-${{ runner.arch }}-"
    restore_keys = step.split("restore-keys: |", 1)[1]
    assert prefix in restore_keys
    save_step = workflow.split("      - name: Save mise data\n", 1)[1].split("\n      - name:", 1)[0]
    assert "github.ref == 'refs/heads/main'" in save_step


@pytest.fixture
def retry_workflow(tmp_path):
    commands = tmp_path / "bin"
    commands.mkdir()
    stub = commands / "chezmoi"
    stub.write_text("""#!/usr/bin/env bash
set -euo pipefail
printf '%s\\n' "$*" >> "$TEST_CALLS"
if [[ " $* " == *" --dry-run "* ]]; then
  attempt=0
  if [[ -f "$TEST_ATTEMPTS" ]]; then
    attempt=$(cat "$TEST_ATTEMPTS")
  fi
  attempt=$((attempt + 1))
  printf '%s\\n' "$attempt" > "$TEST_ATTEMPTS"
  [[ "$attempt" -ge "$TEST_SUCCEED_AT" ]]
else
  exit "$TEST_APPLY_EXIT"
fi
""")
    stub.chmod(0o755)
    sleep = commands / "sleep"
    sleep.write_text('#!/usr/bin/env bash\nprintf "%s\\n" "$*" >> "$TEST_SLEEPS"\n')
    sleep.chmod(0o755)
    calls = tmp_path / "calls"
    sleeps = tmp_path / "sleeps"
    env = {
        **os.environ,
        "PATH": f"{commands}:{os.environ['PATH']}",
        "RUNNER_TEMP": str(tmp_path),
        "CHEZMOI_CACHE_DIR": str(tmp_path / "cache"),
        "CHEZMOI_CONFIG": str(tmp_path / "config"),
        "GITHUB_WORKSPACE": str(tmp_path / "source"),
        "CHEZMOI_DEST": str(tmp_path / "dest"),
        "TEST_CALLS": str(calls),
        "TEST_SLEEPS": str(sleeps),
        "TEST_ATTEMPTS": str(tmp_path / "attempts"),
        "TEST_SUCCEED_AT": "1",
        "TEST_APPLY_EXIT": "0",
    }

    def run(succeed_at=1, apply_exit=0):
        env.update(TEST_SUCCEED_AT=str(succeed_at), TEST_APPLY_EXIT=str(apply_exit))
        prefetch = subprocess.run(
            [str(CI_CHEZMOI_SCRIPT), "prefetch"],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        apply = None
        if prefetch.returncode == 0:
            apply = subprocess.run(
                [str(CI_CHEZMOI_SCRIPT), "apply"],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
        return (
            prefetch,
            apply,
            calls.read_text().splitlines(),
            sleeps.read_text().splitlines() if sleeps.exists() else [],
        )

    return run


@pytest.mark.parametrize("succeed_at", [1, 5])
def test_prefetch_retries_downloads_then_applies_once(retry_workflow, succeed_at):
    prefetch, apply, calls, sleeps = retry_workflow(succeed_at=succeed_at)
    assert prefetch.returncode == 0
    assert apply.returncode == 0
    assert "chezmoi apply started" in apply.stdout
    assert "chezmoi apply finished elapsed_seconds=" in apply.stdout
    assert "result=0" in apply.stdout
    assert len(calls) == succeed_at + 1
    assert all("--dry-run --exclude=scripts" in call for call in calls[:-1])
    assert "--dry-run" not in calls[-1]
    assert sleeps == ["15", "30", "60", "120"][: succeed_at - 1]


def test_prefetch_stops_after_five_failures(retry_workflow):
    prefetch, apply, calls, sleeps = retry_workflow(succeed_at=6)
    assert prefetch.returncode == 1
    assert apply is None
    assert len(calls) == 5
    assert sleeps == ["15", "30", "60", "120"]


def test_apply_failure_is_not_retried(retry_workflow):
    prefetch, apply, calls, sleeps = retry_workflow(apply_exit=42)
    assert prefetch.returncode == 0
    assert apply.returncode == 42
    assert "chezmoi apply finished elapsed_seconds=" in apply.stdout
    assert "result=42" in apply.stdout
    assert len(calls) == 2
    assert sleeps == []


def test_cache_prune_keeps_archives_used_since_restore(tmp_path):
    cache = tmp_path / "cache"
    archives = cache / "external"
    responses = cache / "httpcache" / "redirect"
    archives.mkdir(parents=True)
    responses.mkdir(parents=True)
    used = archives / ("a" * 64)
    superseded = archives / ("b" * 64)
    downloaded = archives / ("c" * 64)
    old_response = responses / "old-response"
    new_response = responses / "new-response"
    for file in (used, superseded, old_response, new_response):
        file.write_bytes(b"example")
    # An old archive can still be current. A new HTTP response can have an old parent.
    os.utime(used, (1, 1))
    os.utime(old_response, (1, 1))
    os.utime(responses, (1, 1))
    summary = tmp_path / "summary"
    env = {
        **os.environ,
        "CHEZMOI_CACHE_DIR": str(cache),
        "RUNNER_TEMP": str(tmp_path),
        "GITHUB_STEP_SUMMARY": str(summary),
    }
    script = CI_CHEZMOI_SCRIPT.with_name("ci-chezmoi-cache.py")

    subprocess.run([sys.executable, str(script), "prepare"], env=env, check=True)
    used.read_bytes()
    downloaded.write_bytes(b"current")
    subprocess.run([sys.executable, str(script), "preview"], env=env, check=True)
    assert superseded.is_file() and old_response.is_file()
    assert "1 unused" in summary.read_text()
    assert used.stat().st_mtime == 1

    subprocess.run([sys.executable, str(script), "prune"], env=env, check=True)
    assert used.is_file() and downloaded.is_file() and new_response.is_file()
    assert not superseded.exists() and not old_response.exists()


def test_cache_prune_keeps_external_archives_without_tracking(tmp_path):
    cache = tmp_path / "cache"
    archives = cache / "external"
    archives.mkdir(parents=True)
    archive = archives / ("a" * 64)
    archive.write_bytes(b"example")
    summary = tmp_path / "summary"
    env = {
        **os.environ,
        "CHEZMOI_CACHE_DIR": str(cache),
        "RUNNER_TEMP": str(tmp_path),
        "GITHUB_STEP_SUMMARY": str(summary),
    }
    script = CI_CHEZMOI_SCRIPT.with_name("ci-chezmoi-cache.py")

    subprocess.run([sys.executable, str(script), "prune"], env=env, check=True)

    assert archive.is_file()
    assert "read tracking unavailable" in summary.read_text()
