"""Verify the OpenShell signing command with real Git and disposable SSH keys."""

import os
import signal
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SIGNER = REPO_ROOT / "src" / "openshell" / "tools" / "sign-commit.py"


def _prepare_signing_fixture(
    tmp_path: Path,
) -> tuple[Path, Path, Path, str, dict[str, str], list[str], Path]:
    guest = tmp_path / "guest"
    host = tmp_path / "host"
    host.mkdir()
    key = host / "disposable"
    email = "agent@example.invalid"
    env = {**os.environ, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}
    subprocess.run(["git", "init", "-q", guest], check=True, env=env)
    git = ["git", "-C", guest]
    subprocess.run([*git, "config", "user.name", "OpenShell Agent"], check=True, env=env)
    subprocess.run([*git, "config", "user.email", email], check=True, env=env)
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", key], check=True, env=env)
    allowed_signers = host / "allowed_signers"
    allowed_signers.write_text(f"{email} {key.with_suffix('.pub').read_text()}", encoding="utf-8")

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    openshell = bin_dir / "openshell"
    openshell.write_text(
        """#!/bin/sh
set -eu
test "$1" = sandbox && test "$2" = exec
shift 2
while [ "$1" != -- ]; do shift; done
shift
exec "$@"
""",
        encoding="utf-8",
    )
    openshell.chmod(0o755)
    env["PATH"] = f"{bin_dir}:{env['PATH']}"
    git = ["git", "-C", guest]
    return guest, host, key, email, env, git, allowed_signers


@contextmanager
def _running_signer(
    host: Path,
    guest: Path,
    key: Path,
    email: str,
    env: dict[str, str],
    extra_args: tuple[str, ...] = (),
    ready_marker: str = "Ready for one signed commit in ",
    timeout: str | None = "10",
) -> Iterator[tuple[subprocess.Popen[bytes], Path]]:
    log = host / "relay.log"
    command: list[str | Path] = [
        sys.executable,
        SIGNER,
        "--gateway",
        "test-gateway",
        "--sandbox",
        "test-guest",
        "--repo",
        guest,
        "--key",
        key,
        "--identity",
        f"OpenShell Agent <{email}>",
        *extra_args,
    ]
    if timeout is not None:
        command.extend(["--timeout", timeout])
    with (
        log.open("wb") as output,
        subprocess.Popen(
            command,
            stdout=output,
            stderr=subprocess.STDOUT,
            env=env,
        ) as relay,
    ):
        try:
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and relay.poll() is None:
                if ready_marker in log.read_text(encoding="utf-8"):
                    break
                time.sleep(0.05)
            else:
                raise AssertionError(log.read_text(encoding="utf-8"))
            yield relay, log
        finally:
            if relay.poll() is None:
                relay.kill()


def _verify_commits(host: Path, guest: Path, allowed_signers: Path, env: dict[str, str], *revs: str) -> None:
    host_clone = host / "verify"
    subprocess.run(["git", "clone", "-q", "--no-local", guest, host_clone], check=True, env=env)
    for rev in revs:
        subprocess.run(
            ["git", "-C", host_clone, "-c", f"gpg.ssh.allowedSignersFile={allowed_signers}", "verify-commit", rev],
            check=True,
            env=env,
        )


def test_host_signer_completes_one_guest_commit(tmp_path: Path) -> None:
    guest, host, key, email, env, git, allowed_signers = _prepare_signing_fixture(tmp_path)
    with _running_signer(host, guest, key, email, env) as (relay, log):
        subprocess.run(
            [*git, "commit", "-S", "--allow-empty", "-m", "Sign in the guest"],
            check=True,
            env=env,
            timeout=12,
        )
        assert relay.wait(timeout=5) == 0, log.read_text(encoding="utf-8")

    _verify_commits(host, guest, allowed_signers, env, "HEAD")

    before = subprocess.check_output([*git, "rev-parse", "HEAD"], env=env)
    second = subprocess.run(
        [*git, "commit", "-S", "--allow-empty", "-m", "Request a second signature"],
        check=False,
        env=env,
        timeout=12,
    )
    assert second.returncode != 0
    assert subprocess.check_output([*git, "rev-parse", "HEAD"], env=env) == before


@pytest.mark.parametrize(
    ("expected_args", "diagnostic"),
    [
        (("--expected-parent", "0" * 40), "authorized parent as its sole parent"),
        (("--expected-tree", "0" * 40), "Commit tree does not match the authorized object ID"),
        (("--expected-message-sha256", "0" * 64), "Commit message does not match the authorized message"),
    ],
)
def test_host_signer_rejects_an_unapproved_commit(
    tmp_path: Path, expected_args: tuple[str, ...], diagnostic: str
) -> None:
    guest, host, key, email, env, git, _ = _prepare_signing_fixture(tmp_path)
    subprocess.run([*git, "commit", "--allow-empty", "-m", "Baseline"], check=True, env=env)
    before = subprocess.check_output([*git, "rev-parse", "HEAD"], env=env)
    with _running_signer(host, guest, key, email, env, expected_args) as (relay, log):
        git_request = subprocess.Popen(
            [*git, "commit", "-S", "--allow-empty", "-m", "Must not be signed"],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        try:
            assert relay.wait(timeout=5) != 0, log.read_text(encoding="utf-8")
            assert diagnostic in log.read_text(encoding="utf-8")
        finally:
            with suppress(ProcessLookupError):
                os.killpg(git_request.pid, signal.SIGKILL)
            git_request.wait(timeout=5)
        assert git_request.returncode != 0
        assert subprocess.check_output([*git, "rev-parse", "HEAD"], env=env) == before


def test_session_signer_completes_multiple_commits_and_cleans_up_on_sigterm(tmp_path: Path) -> None:
    guest, host, key, email, env, git, allowed_signers = _prepare_signing_fixture(tmp_path)
    with _running_signer(
        host,
        guest,
        key,
        email,
        env,
        extra_args=("--session", "--max-commits", "5"),
        ready_marker="Ready for session commit signing in ",
        timeout="15",
    ) as (relay, log):
        assert "(up to 5 commits)" in log.read_text(encoding="utf-8")
        signer_program = Path(
            subprocess.check_output([*git, "config", "--get", "gpg.ssh.program"], env=env, text=True).strip()
        )
        signing_key = Path(
            subprocess.check_output([*git, "config", "--get", "user.signingkey"], env=env, text=True).strip()
        )
        relay_dir = signer_program.parent
        assert signer_program.name == "sign.sh"
        assert signing_key == relay_dir / "key.pub"
        assert signer_program.is_file()
        assert signing_key.is_file()
        assert subprocess.check_output([*git, "config", "--get", "gpg.format"], env=env, text=True).strip() == "ssh"
        assert (
            subprocess.check_output([*git, "config", "--get", "commit.gpgsign"], env=env, text=True).strip() == "true"
        )

        (guest / "first.txt").write_text("first\n", encoding="utf-8")
        subprocess.run([*git, "add", "first.txt"], check=True, env=env)
        subprocess.run([*git, "commit", "-S", "-m", "First session commit"], check=True, env=env, timeout=12)

        (guest / "second.txt").write_text("second\n", encoding="utf-8")
        subprocess.run([*git, "add", "second.txt"], check=True, env=env)
        subprocess.run([*git, "commit", "-m", "Second session commit"], check=True, env=env, timeout=12)

        relay.terminate()
        assert relay.wait(timeout=5) == 0, log.read_text(encoding="utf-8")
        assert not relay_dir.exists()

    _verify_commits(host, guest, allowed_signers, env, "HEAD~1", "HEAD")


def test_session_signer_stops_at_max_commits(tmp_path: Path) -> None:
    guest, host, key, email, env, git, allowed_signers = _prepare_signing_fixture(tmp_path)
    with _running_signer(
        host,
        guest,
        key,
        email,
        env,
        extra_args=("--session", "--max-commits", "2"),
        ready_marker="Ready for session commit signing in ",
        timeout="15",
    ) as (relay, log):
        relay_dir = Path(
            subprocess.check_output([*git, "config", "--get", "gpg.ssh.program"], env=env, text=True).strip()
        ).parent
        subprocess.run([*git, "commit", "-S", "--allow-empty", "-m", "Commit 1"], check=True, env=env, timeout=12)
        subprocess.run([*git, "commit", "-S", "--allow-empty", "-m", "Commit 2"], check=True, env=env, timeout=12)
        assert relay.wait(timeout=5) == 0, log.read_text(encoding="utf-8")
        assert "Session complete: signed 2 commit(s)" in log.read_text(encoding="utf-8")
        assert not relay_dir.exists()

    _verify_commits(host, guest, allowed_signers, env, "HEAD~1", "HEAD")

    before = subprocess.check_output([*git, "rev-parse", "HEAD"], env=env)
    third = subprocess.run(
        [*git, "commit", "-S", "--allow-empty", "-m", "Commit 3"],
        check=False,
        env=env,
        timeout=12,
    )
    assert third.returncode != 0
    assert subprocess.check_output([*git, "rev-parse", "HEAD"], env=env) == before


@pytest.mark.parametrize(
    ("env_var", "bad_value"),
    [
        ("GIT_AUTHOR_NAME", "Wrong Author"),
        ("GIT_AUTHOR_EMAIL", "wrong-author@example.invalid"),
        ("GIT_COMMITTER_NAME", "Wrong Committer"),
        ("GIT_COMMITTER_EMAIL", "wrong-committer@example.invalid"),
    ],
)
def test_session_signer_rejects_mismatched_identity(tmp_path: Path, env_var: str, bad_value: str) -> None:
    guest, host, key, email, env, git, _ = _prepare_signing_fixture(tmp_path)
    commit_env = {**env, env_var: bad_value}
    with _running_signer(
        host,
        guest,
        key,
        email,
        env,
        extra_args=("--session", "--max-commits", "3"),
        ready_marker="Ready for session commit signing in ",
        timeout="10",
    ) as (relay, log):
        relay_dir = Path(
            subprocess.check_output([*git, "config", "--get", "gpg.ssh.program"], env=env, text=True).strip()
        ).parent
        git_request = subprocess.Popen(
            [*git, "commit", "-S", "--allow-empty", "-m", "Mismatched identity"],
            env=commit_env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        try:
            assert relay.wait(timeout=5) != 0, log.read_text(encoding="utf-8")
            assert "Commit headers do not match the authorized signing identity" in log.read_text(encoding="utf-8")
            assert git_request.wait(timeout=5) != 0
        finally:
            with suppress(ProcessLookupError):
                os.killpg(git_request.pid, signal.SIGKILL)
            git_request.wait(timeout=5)
        assert not relay_dir.exists()
        assert subprocess.run([*git, "rev-parse", "--verify", "HEAD"], check=False, env=env).returncode != 0


@pytest.mark.parametrize(
    "bad_args",
    [
        ("--session", "--expected-parent", "0" * 40),
        ("--session", "--expected-tree", "0" * 40),
        ("--session", "--expected-message-sha256", "0" * 64),
        ("--session", "--max-commits", "0"),
        ("--session", "--max-commits", "-1"),
    ],
)
def test_session_signer_rejects_invalid_flag_combinations(tmp_path: Path, bad_args: tuple[str, ...]) -> None:
    guest, _, key, email, env, _, _ = _prepare_signing_fixture(tmp_path)
    result = subprocess.run(
        [
            sys.executable,
            SIGNER,
            "--gateway",
            "test-gateway",
            "--sandbox",
            "test-guest",
            "--repo",
            guest,
            "--key",
            key,
            "--identity",
            f"OpenShell Agent <{email}>",
            *bad_args,
        ],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert result.returncode == 2
    assert result.stderr.strip()


def test_session_signer_cleans_up_on_sigint_with_default_timeout(tmp_path: Path) -> None:
    guest, host, key, email, env, git, _ = _prepare_signing_fixture(tmp_path)
    with _running_signer(
        host,
        guest,
        key,
        email,
        env,
        extra_args=("--session",),
        ready_marker="Ready for session commit signing in ",
        timeout=None,
    ) as (relay, log):
        relay_dir = Path(
            subprocess.check_output([*git, "config", "--get", "gpg.ssh.program"], env=env, text=True).strip()
        ).parent
        assert relay_dir.is_dir()
        relay.send_signal(signal.SIGINT)
        assert relay.wait(timeout=5) == 0, log.read_text(encoding="utf-8")
        assert not relay_dir.exists()
