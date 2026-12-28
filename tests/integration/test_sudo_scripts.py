"""System changes are skipped, not prompted for, when sudo needs a password."""

import os
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).parents[2]
SCRIPT = REPO / "src" / "chezmoi" / ".chezmoiscripts" / "run_after_02_set-default-shell.sh.tmpl"


def _run(tmp_path: Path, login_shell: str, *, passwordless: bool) -> tuple[subprocess.CompletedProcess[str], str]:
    rendered = subprocess.run(
        [
            "chezmoi",
            "execute-template",
            "--source",
            str(REPO),
            "--override-data",
            '{"zsh": {"set_as_default_login_shell": true}}',
        ],
        input=SCRIPT.read_text(),
        capture_output=True,
        check=True,
        text=True,
    ).stdout
    calls = tmp_path / "calls"
    fakes = {
        "sudo": f'[ "$1" = -n ] && exit {0 if passwordless else 1}\necho "$*" >> {calls}',
        "getent": f"echo 'user:x:1000:1000::/home/user:{login_shell}'",
        "dscl": f"echo 'UserShell: {login_shell}'",
        "zsh": "exit 0",
    }
    for name, body in fakes.items():
        (tmp_path / name).write_text(f"#!/bin/sh\n{body}\n")
        (tmp_path / name).chmod(0o755)
    env = {**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}"}
    result = subprocess.run(["bash"], input=rendered, capture_output=True, check=False, env=env, text=True)
    return result, calls.read_text() if calls.exists() else ""


@pytest.mark.integration
@pytest.mark.parametrize(
    ("login_shell", "passwordless", "changes"),
    [("/bin/bash", True, True), ("/bin/bash", False, False), ("/usr/bin/zsh", True, False)],
)
def test_default_shell_change_needs_passwordless_sudo(tmp_path, login_shell, passwordless, changes):
    result, calls = _run(tmp_path, login_shell, passwordless=passwordless)

    assert result.returncode == 0, result.stderr
    assert ("chsh" in calls) is changes
