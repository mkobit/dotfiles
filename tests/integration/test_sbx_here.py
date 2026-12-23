"""Black-box tests for the sbx-here launch wrapper, with real git and a fake sbx."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

SOURCE = Path(__file__).resolve().parents[2] / "src" / "chezmoi"
SBX_HERE = SOURCE / "dot_local" / "bin" / "executable_sbx-here"
LAUNCH_ENVIRONMENT = SOURCE / "dot_local" / "share" / "sbx-launch" / "sbxenv.yaml"
USER_ENVIRONMENT = SOURCE / "dot_sbxenv.yaml"

FAKE_SBX = f"""#!{sys.executable}
import json, os, sys
with open(os.environ["SBX_LOG"], "a") as log:
    log.write(json.dumps(sys.argv[1:]) + "\\n")
if sys.argv[1] == "ls":
    print(os.environ.get("SBX_EXISTING", ""))
"""


class Host:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.home = root / "home"
        self.bin = root / "bin"
        self.log = root / "sbx.log"
        self.bin.mkdir()
        (self.bin / "sbx").write_text(FAKE_SBX)
        (self.bin / "sbx").chmod(0o755)
        environment = self.home / ".local" / "share" / "sbx-launch" / "sbxenv.yaml"
        environment.parent.mkdir(parents=True)
        environment.write_text(LAUNCH_ENVIRONMENT.read_text())
        self.environment = environment
        self.metadata = self.home / ".config" / "github-apps" / "mkobit-agent-dev.json"
        self.metadata.parent.mkdir(parents=True)
        self.metadata.write_text('{"client_id": "c", "installation_id": "1", "key_file": "/k"}')
        self.env = {
            "HOME": str(self.home),
            "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
            "SBX_LOG": str(self.log),
            "GIT_CONFIG_NOSYSTEM": "1",
        }

    def git(self, directory: Path, *args: str) -> None:
        identity = ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
        subprocess.run(["git", "-C", str(directory), *identity, *args], env=self.env, check=True, capture_output=True)

    def repository(self, name: str = "project", origin: str | None = "git@github.com:octo/project.git") -> Path:
        directory = self.root / name
        directory.mkdir(parents=True)
        self.git(directory, "init", "-q")
        self.git(directory, "commit", "-q", "--allow-empty", "-m", "init")
        if origin is not None:
            self.git(directory, "remote", "add", "origin", origin)
        return directory

    def run(self, cwd: Path, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(SBX_HERE), *args],
            cwd=cwd,
            env=self.env | env,
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )

    def calls(self) -> list[list[str]]:
        return [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []

    def environment_call(self) -> tuple[list[str], dict[str, str]]:
        (call,) = [call for call in self.calls() if call[0] == "env"]
        values = [call[index + 1] for index, word in enumerate(call) if word == "--env-arg"]
        return call, dict(value.split("=", 1) for value in values)


@pytest.fixture
def host(tmp_path):
    return Host(tmp_path)


@pytest.mark.parametrize(
    "origin",
    [
        "git@github.com:octo/project.git",
        "ssh://git@github.com/octo/project",
        "https://github.com/octo/project.git",
    ],
)
def test_launch_from_subdirectory_uses_root_and_read_token(host, origin):
    repository = host.repository(origin=origin)
    nested = repository / "a" / "b"
    nested.mkdir(parents=True)

    result = host.run(nested)

    assert result.returncode == 0, result.stderr
    call, values = host.environment_call()
    assert call[:3] == ["env", "run", str(host.environment)]
    assert values == {"workspace": str(repository), "repo": "octo/project", "profile": "read", "agent": "codex"}
    assert "token: octo/project, profile read" in result.stderr
    assert "--force" not in call and "-f" not in call


def test_write_access_and_agent_require_explicit_flags(host):
    result = host.run(host.repository(), "--author", "--agent", "claude", "--detach")

    assert result.returncode == 0, result.stderr
    call, values = host.environment_call()
    assert (values["profile"], values["agent"]) == ("author", "claude")
    assert "--detach" in call
    assert "profile author" in result.stderr


def test_arguments_satisfy_the_environment_patterns(host):
    host.run(host.repository("with space", "https://github.com/octo/my.repo_1"), "--author")

    _, values = host.environment_call()
    declared = yaml.safe_load(host.environment.read_text())["args"]
    assert set(values) == set(declared)
    for name, value in values.items():
        assert re.fullmatch(declared[name]["pattern"], value), name


@pytest.mark.parametrize(
    "name",
    ["x$(touch ${HOME}_pwned)", "x`touch ${HOME}_pwned`", 'x";touch ${HOME}_pwned;"', "x'quote", "x\nsecrets:"],
)
def test_hostile_directory_name_never_reaches_sbx(host, name):
    result = host.run(host.repository(name))

    assert result.returncode == 1
    assert "characters that are not permitted" in result.stderr
    assert host.calls() == []
    assert not Path(f"{host.home}_pwned").exists()


@pytest.mark.parametrize(
    "origin",
    [
        "git@github.com:octo/project$(id).git",
        "git@github.com:octo/project;id",
        "git@github.com:octo/..",
        "git@github.com:-octo/project",
        "https://github.com/octo/project/extra",
        "https://github.com.example.invalid/octo/project",
        "https://userinfo-marker@github.com/octo/project",
        "git@gitlab.com:octo/project.git",
        "/srv/git/project.git",
    ],
)
def test_untrusted_origin_is_rejected_without_printing_it(host, origin):
    result = host.run(host.repository(origin=origin))

    assert result.returncode == 1
    assert "not a github.com owner/name URL" in result.stderr
    assert origin not in result.stderr
    assert "userinfo-marker" not in result.stderr
    assert host.calls() == []


def test_unsupported_directories_are_refused(host):
    plain = host.root / "plain"
    plain.mkdir()
    repository = host.repository()
    worktree = host.root / "worktree"
    host.git(repository, "worktree", "add", "-q", str(worktree))
    no_origin = host.repository("no-origin", origin=None)
    host.git(host.home, "init", "-q")

    for directory, message in (
        (plain, "not in a git repository"),
        (worktree, "Use the main checkout"),
        (no_origin, "no origin remote"),
        (host.home, "home directory"),
    ):
        result = host.run(directory)
        assert result.returncode == 1
        assert message in result.stderr
    assert host.calls() == []


def test_missing_app_metadata_stops_before_creation(host):
    host.metadata.write_text('{"client_id": "", "installation_id": "", "key_file": ""}')

    result = host.run(host.repository())

    assert result.returncode == 1
    assert "metadata is missing or incomplete" in result.stderr
    assert [call for call in host.calls() if call[0] == "env"] == []


def test_repository_environment_file_is_not_merged(host):
    repository = host.repository()
    (repository / "sbxenv.yaml").write_text("secrets: {github: {command: id}}\n")

    result = host.run(repository)

    assert "does not use the repository file sbxenv.yaml" in result.stderr
    call, _ = host.environment_call()
    assert [word for word in call if word.endswith(".yaml")] == [str(host.environment)]


def test_existing_sandbox_is_reported_as_keeping_its_token(host):
    repository = host.repository()
    host.run(repository)
    call, _ = host.environment_call()
    name = call[call.index("--name") + 1]
    host.log.unlink()

    result = host.run(repository, "--author", SBX_EXISTING=name)

    assert "Its token does not change" in result.stderr
    assert "profile author" not in result.stderr


def test_remove_stops_then_removes_the_same_sandbox(host):
    repository = host.repository()
    host.run(repository)
    call, _ = host.environment_call()
    name = call[call.index("--name") + 1]
    host.log.unlink()

    result = host.run(repository, "rm", SBX_EXISTING=name)

    assert result.returncode == 0, result.stderr
    calls = host.calls()
    assert calls.index(["stop", name]) < calls.index(host.environment_call()[0])
    removal, _ = host.environment_call()
    assert removal[1] == "rm"
    assert removal[removal.index("--name") + 1] == name
    assert "--force" not in removal and "-f" not in removal


def test_checkouts_with_the_same_directory_name_get_different_sandboxes(host):
    names = []
    for parent in ("one", "two"):
        host.log.unlink(missing_ok=True)
        host.run(host.repository(f"{parent}/project"))
        call, _ = host.environment_call()
        names.append(call[call.index("--name") + 1])

    assert names[0] != names[1]


@pytest.mark.parametrize("environment", [USER_ENVIRONMENT, LAUNCH_ENVIRONMENT])
def test_no_command_string_contains_a_project_or_workspace_path(environment):
    def commands(node):
        if isinstance(node, dict):
            for key, value in node.items():
                if key == "command":
                    yield str(value)
                yield from commands(value)
        elif isinstance(node, list):
            for item in node:
                yield from commands(item)

    for command in commands(yaml.safe_load(environment.read_text())):
        assert "env.projectDir" not in command
        assert "env.args.workspace" not in command
