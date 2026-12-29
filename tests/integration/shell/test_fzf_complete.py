"""Drive the first-party fzf Tab completion modules in a real terminal."""

import os
import pty
import select
import shutil
import subprocess
import time
from pathlib import Path

import pytest

DOTFILES = Path(__file__).parents[3] / "src" / "chezmoi" / "dot_dotfiles"
BASH_COMPLETION = Path("/usr/share/bash-completion/bash_completion")


def _read_for(fd: int, seconds: float) -> None:
    deadline = time.monotonic() + seconds
    while (left := deadline - time.monotonic()) > 0:
        if select.select([fd], [], [], left)[0]:
            os.read(fd, 4096)


def _complete(argv: list[str], setup: list[str], typed: str, cwd: Path) -> str:
    """Type text, press Tab, and return the resulting command line."""
    leader, follower = pty.openpty()
    shell = subprocess.Popen(
        argv,
        cwd=cwd,
        stdin=follower,
        stdout=follower,
        stderr=follower,
        start_new_session=True,
        env={**os.environ, "HOME": str(cwd), "TERM": "xterm"},
    )
    os.close(follower)
    try:
        for line in setup:
            os.write(leader, f"{line}\n".encode())
            _read_for(leader, 1.5)
        os.write(leader, f"{typed}\t".encode())
        _read_for(leader, 1.5)
        os.write(leader, b"\x14")
        _read_for(leader, 0.5)
        return (cwd / ".line").read_text().rstrip("\n")
    finally:
        shell.kill()
        shell.wait()
        os.close(leader)


def _zsh(typed: str, pick: str, cwd: Path) -> str:
    setup = [
        "autoload -Uz compinit && compinit -u -D",
        f"source '{DOTFILES}/zsh/fzf_complete/widget.zsh'",
        f"fzf() {{ grep -E '{pick}' }}",
        "dump() { print -r -- $BUFFER > .line }; zle -N dump; bindkey '^T' dump",
    ]
    return _complete(["zsh", "-f", "-i"], setup, typed, cwd)


def _bash(typed: str, pick: str, cwd: Path) -> str:
    setup = [
        f"source {BASH_COMPLETION}",
        f"source '{DOTFILES}/bash/fzf_complete.sh'",
        f"fzf() {{ grep -E '{pick}'; }}",
        "dump() { printf '%s\\n' \"$READLINE_LINE\" > .line; }",
        "bind -x '\"\\C-t\": dump'",
    ]
    return _complete(["bash", "--norc", "--noprofile", "-i"], setup, typed, cwd)


@pytest.fixture
def work(tmp_path: Path) -> Path:
    for name in ("alpha.txt", "beta.txt"):
        (tmp_path / name).touch()
    (tmp_path / "with space").mkdir()
    return tmp_path


@pytest.fixture(params=["zsh", "bash"])
def complete(request: pytest.FixtureRequest):
    if not shutil.which(request.param) or (request.param == "bash" and not BASH_COMPLETION.exists()):
        pytest.skip(f"{request.param} completion is not available")
    return {"zsh": _zsh, "bash": _bash}[request.param]


@pytest.mark.integration
@pytest.mark.parametrize(
    ("typed", "pick", "expected"),
    [
        ("cat al", ".", "cat alpha.txt"),
        ("cat ", "beta", "cat beta.txt"),
        ("cd wi", ".", "cd with\\ space/"),
        ("cat nomatch", ".", "cat nomatch"),
        ("true && cat al", ".", "true && cat alpha.txt"),
        ("true | cd wi", ".", "true | cd with\\ space/"),
    ],
)
def test_tab_inserts_the_chosen_candidate(complete, work: Path, typed: str, pick: str, expected: str):
    assert complete(typed, pick, work).rstrip() == expected


@pytest.mark.integration
def test_tab_inserts_every_chosen_candidate(complete, work: Path):
    assert sorted(complete("cat ", "alpha|beta", work).split()) == ["alpha.txt", "beta.txt", "cat"]
