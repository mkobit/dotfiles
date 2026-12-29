"""The eza aliases list files in shells where stdin is not a terminal."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest
from test_fzf_complete import _complete

from chezmoi_cli import ChezmoiCli

SHELLS = {"bash": ["bash", "--norc", "--noprofile"], "zsh": ["zsh", "-f"]}
ALIAS_NAMES = ("ls", "ll", "la", "l", "tree", "lt", "treea")


@pytest.fixture(params=SHELLS)
def shell(request: pytest.FixtureRequest) -> str:
    if not shutil.which(request.param) or not shutil.which("eza"):
        pytest.skip(f"{request.param} and eza are necessary")
    return request.param


@pytest.fixture
def aliases(shell: str, tmp_path: Path) -> Path:
    template = f'{{{{ template "shell/eza.sh" (merge (dict "shell" "{shell}") .) }}}}'
    rendered = ChezmoiCli(source=Path.cwd()).execute_template(template).run(check=True).stdout
    if "alias ls=" not in rendered:
        pytest.skip("eza is disabled in this chezmoi configuration")
    script = tmp_path / "eza.sh"
    script.write_text(rendered)
    return script


@pytest.fixture
def work(tmp_path: Path) -> Path:
    directory = tmp_path / "work"
    (directory / "nested").mkdir(parents=True)
    (directory / "top.txt").touch()
    (directory / "nested" / "inner.txt").touch()
    return directory


def _run(shell: str, aliases: Path, command: str, cwd: Path, stdin: str | None) -> str:
    setup = "shopt -s expand_aliases\n" if shell == "bash" else ""
    result = subprocess.run(
        [*SHELLS[shell], "-c", f"{setup}source '{aliases}'\neval '{command}'"],
        cwd=cwd,
        input=stdin,
        stdin=subprocess.DEVNULL if stdin is None else None,
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    return result.stdout


@pytest.mark.integration
@pytest.mark.parametrize("stdin", [None, ""], ids=["devnull", "pipe"])
@pytest.mark.parametrize("name", ALIAS_NAMES)
def test_alias_without_path_lists_current_directory(shell, aliases, work, name, stdin):
    assert "top.txt" in _run(shell, aliases, name, work, stdin)


@pytest.mark.integration
@pytest.mark.parametrize("command", ["ls nested", "ll nested", "lt nested", "tree -L 1 nested"])
def test_alias_with_path_lists_only_that_path(shell, aliases, work, command):
    output = _run(shell, aliases, command, work, None)
    assert "inner.txt" in output
    assert "top.txt" not in output


@pytest.mark.integration
def test_explicit_stdin_option_reads_paths_from_pipe(shell, aliases, work):
    output = _run(shell, aliases, "ls --stdin", work, "nested\n")
    assert "inner.txt" in output
    assert "top.txt" not in output


@pytest.mark.integration
@pytest.mark.parametrize("with_completion", [False, True], ids=["without-eza-function", "with-eza-function"])
def test_bash_alias_completions(tmp_path, monkeypatch, with_completion):
    if not shutil.which("bash"):
        pytest.skip("bash is necessary")

    eza = tmp_path / "eza"
    eza.write_text("#!/bin/sh\nexit 0\n")
    eza.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path), prepend=os.pathsep)
    monkeypatch.delenv("BASH_ENV", raising=False)

    rendered = (
        ChezmoiCli(source=Path.cwd())
        .execute_template(
            '{{ template "shell/eza.sh" . }}',
            override_data={"shell": "bash", "local": {"bin": {"eza": {"installation_method": "github_releases"}}}},
        )
        .run(check=True)
        .stdout
    )
    setup = "_eza() { :; }" if with_completion else "unset -f _eza"
    result = subprocess.run(
        [*SHELLS["bash"], "-e", "-s"],
        input=f"{setup}\n{rendered}\nalias {' '.join(ALIAS_NAMES)} >/dev/null\ncomplete -p\n",
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    expected = (
        {f"complete -o bashdefault -o default -F _eza {name}" for name in ALIAS_NAMES} if with_completion else set()
    )
    assert set(result.stdout.splitlines()) == expected


@pytest.mark.integration
def test_zsh_alias_completes_as_eza(shell, aliases, work):
    if shell != "zsh":
        pytest.skip("bash attaches completion to the alias name")
    setup = [
        "autoload -Uz compinit && compinit -u -D",
        "_probe() { compadd probe-word }; compdef _probe eza",
        f"source '{aliases}'",
        "dump() { print -r -- $BUFFER > .line }; zle -N dump; bindkey '^T' dump",
    ]
    assert _complete(["zsh", "-f", "-i"], setup, "ls probe", work).strip() == "ls probe-word"
