"""Check how chezmoi delivers AI content: the input folders, the archives, and the after-apply script.

The tests of ``src/python/ai_content`` cover the compiler and the installer.
"""

import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tomllib
from pathlib import Path

import pytest

from chezmoi_cli import ChezmoiCli

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
SOURCE_ROOT = REPOSITORY_ROOT / "src/chezmoi"
PYTHON = REPOSITORY_ROOT / "src/python"
SCRIPT = ".chezmoiscripts/run_after_ai-content.sh.tmpl"
AUTHORED = "dot_local/share/dotfiles-ai/exact_authored"
ROOT = ".local/share/dotfiles-ai"
FAKE_HOST = PYTHON / "ai_content/tests/fake_host.py"
OLD_PLUGINS = ("chezmoi", "egm", "obsidian")
BASE_PACKAGES = {
    "agent-workflows",
    "beads-workflows",
    "code-writing",
    "diataxis",
    "openshell",
    "socratic-tutor",
    "writing-guidelines",
}


class Machine:
    """A copy of the AI part of the source, a temporary home, and fake host commands."""

    def __init__(self, root: Path) -> None:
        self.root, self.source, self.home = root, root / "src/chezmoi", root / "home"
        self.home.mkdir()
        self.config = root / "chezmoi.toml"
        for name in (
            ".chezmoi.toml.tmpl",
            ".chezmoidata",
            ".chezmoidata.toml",
            ".chezmoitemplates",
            ".chezmoiignore.tmpl",
            ".chezmoiexternals/ai-archives.toml.tmpl",
            SCRIPT,
            AUTHORED,
        ):
            target = self.source / name
            target.parent.mkdir(parents=True, exist_ok=True)
            copy = shutil.copytree if (SOURCE_ROOT / name).is_dir() else shutil.copy2
            copy(SOURCE_ROOT / name, target)
        for package in ("ai_content", "skill_filter"):
            ignored = shutil.ignore_patterns("tests", "__pycache__")
            shutil.copytree(PYTHON / package, root / "src/python" / package, ignore=ignored)
        commands = root / "bin"
        commands.mkdir()
        for name in ("claude", "codex", "agy"):
            (commands / name).write_text(f'#!/bin/sh\nexec "{sys.executable}" -I -S -B "{FAKE_HOST}" {name} "$@"\n')
            (commands / name).chmod(0o755)
        path = os.pathsep.join([str(commands), "/usr/bin", "/bin"])
        self.environment = {"HOME": str(self.home), "PATH": path, "CI": "true"}
        executable = shutil.which("chezmoi")
        assert executable is not None
        (commands / "chezmoi").symlink_to(executable)
        self.cli = ChezmoiCli(
            source=self.source,
            destination=self.home,
            config=self.config,
            cache=root / "cache",
            persistent_state=root / "state.boltdb",
            no_tty=True,
        )
        # The real archives need the network.
        for name in OLD_PLUGINS:
            (self.source / f".chezmoidata/ai/plugins/{name}.toml").unlink()
        self.write(".chezmoidata/ai/plugins/fixture.toml", "[ai.plugins]\n")
        self.run(self.cli.init(prompt_defaults=True))
        text = self.config.read_text()
        for name in OLD_PLUGINS:
            text = text.replace(f"[data.ai.plugins.{name}]", f"[data.unused.{name}]")
        self.config.write_text(text)

    def write(self, name: str, text: str) -> None:
        (self.source / name).parent.mkdir(parents=True, exist_ok=True)
        (self.source / name).write_text(text)

    def run(self, invocation, check=True, **options):
        result = invocation.run(env=self.environment, cwd=self.root, timeout=120, **options)
        assert not check or result.returncode == 0, result.stderr
        return result

    def apply(self, *, check=True):
        return self.run(self.cli.apply(), check=check)

    def script(self, *arguments: str, check=True):
        script = self.root / "ai-content.sh"
        script.write_text(self.run(self.cli.execute_template(file=self.source / SCRIPT)).stdout)
        return self.command("sh", str(script), *arguments, check=check)

    def command(self, *arguments: str, check=True, **environment: str):
        environment = {**self.environment, **environment}
        result = subprocess.run(
            arguments, capture_output=True, check=False, cwd=self.root, env=environment, text=True, timeout=120
        )
        assert not check or result.returncode == 0, result.stderr
        return result

    def packages(self, host: str) -> set[str]:
        plugins = self.home / ROOT / "built" / host / "dotfiles/plugins"
        return {path.name for path in plugins.iterdir()} if plugins.is_dir() else set()

    def hosts(self, name: str):
        return json.loads((self.home / f"{name}.json").read_text())

    def add_upstream(self) -> None:
        files = {
            ".claude-plugin/marketplace.json": json.dumps(
                {"name": "upstream", "plugins": [{"name": "up", "source": "./"}]}
            ),
            ".claude-plugin/plugin.json": '{"name": "up", "version": "1"}',
            # chezmoi must not change or omit a file of an archive.
            "AGENTS.md": "# Upstream",
            "expected_fixture": "x",
        }
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
            for path, content in files.items():
                info = tarfile.TarInfo(f"top/{path}")
                info.size = len(content)
                archive.addfile(info, io.BytesIO(content.encode()))
        archives = self.root / "upstream"
        archives.mkdir()
        (archives / "fixture.tar.gz").write_bytes(buffer.getvalue())
        plugin = {
            "installation_method": "chezmoi_external",
            "repo": "owner/fixture",
            "ref": "a" * 40,
            "sha256": hashlib.sha256(buffer.getvalue()).hexdigest(),
            "hosts": ["claude"],
        }
        lines = [f"{key} = {json.dumps(value)}" for key, value in plugin.items()]
        self.write(".chezmoidata/ai/plugins/fixture.toml", "\n".join(["[ai.plugins.fixture]", *lines, ""]))
        with self.config.open("a") as config:
            url = json.dumps((archives / "fixture.tar.gz").as_uri())
            config.write(f"\n[data.ai.skills.hosts.github]\nurl_format = {url}\n")
        catalog = self.root / "catalog.json"
        catalog.write_text(json.dumps({"plugins": {"fixture": plugin}}))
        paths = {"--catalog": catalog, "--archives": archives, "--locks": self.source / ".ai-lock"}
        arguments = [str(item) for pair in paths.items() for item in pair]
        package = str(self.root / "src/python/ai_content")
        self.command(sys.executable, "-B", "-m", "ai_content", "lock", *arguments, PYTHONPATH=package)


@pytest.fixture
def machine(tmp_path):
    return Machine(tmp_path)


def test_apply_installs_the_base_plugins_and_is_idempotent(machine):
    machine.apply()
    for host in ("claude", "codex", "cursor", "antigravity"):
        assert machine.packages(host) == BASE_PACKAGES
    for name in ("claude", "codex"):
        assert set(machine.hosts(name)["plugins"]) == {f"{plugin}@dotfiles" for plugin in BASE_PACKAGES}
    assert (machine.home / ".cursor/plugins/local/code-writing/skills/black-box-testing/SKILL.md").is_file()
    authored = machine.home / ROOT / "authored/dotfiles"
    assert not (authored / "AGENTS.md").exists()
    assert not (authored / "beads-workflows/README.md").exists()

    (machine.home / "calls").write_text("")
    assert machine.apply().stdout == ""
    assert (machine.home / "calls").read_text() == ""
    assert machine.run(machine.cli.diff(exclude=("scripts",))).stdout == ""
    machine.script("verify")


@pytest.mark.skipif(shutil.which("agy") is None, reason="AGY is not installed")
def test_built_plugin_passes_native_agy_validation(machine):
    machine.apply()
    plugin = machine.home / ROOT / "built/antigravity/dotfiles/plugins/agent-workflows"
    result = machine.command(str(shutil.which("agy")), "plugin", "validate", str(plugin), "--json")
    components = json.loads(result.stdout)["components"]
    assert components["hooks"] == 0
    assert components["skills"] == len(list((plugin / "skills").iterdir()))


def test_guest_configuration_has_no_cursor_content(machine):
    # The image also selects downloads, so take only its hosts.
    guest = tomllib.loads((REPOSITORY_ROOT / "src/openshell/images/shared/sandbox-chezmoi.toml").read_text())
    hosts = guest["data"]["ai"]["default_hosts"]
    lines = machine.config.read_text().splitlines()
    machine.config.write_text(
        "\n".join(
            f"default_hosts = {json.dumps(hosts)}" if line.startswith("default_hosts") else line for line in lines
        )
    )
    machine.apply()
    assert machine.packages("claude") == BASE_PACKAGES
    assert machine.packages("cursor") == set()
    assert not (machine.home / ".cursor/plugins/local").exists()


def test_antigravity_is_not_changed_when_it_is_not_selected(machine):
    text, count = re.subn(
        r'(\[data\.local\.bin\.agy\]\ninstallation_method = )"\w+"', r'\1"none"', machine.config.read_text()
    )
    assert count == 1
    machine.config.write_text(text)
    machine.apply()
    assert not (machine.home / "agy.json").exists()


def test_upstream_archive_is_installed_and_removed(machine):
    machine.add_upstream()
    machine.apply()
    package = machine.home / ROOT / "built/claude/upstream"
    assert (package / "AGENTS.md").read_text() == "# Upstream"
    assert (package / "expected_fixture").is_file()
    assert "up@upstream" in machine.hosts("claude")["plugins"]
    machine.write(".chezmoidata/ai/plugins/fixture.toml", "[ai.plugins]\n")
    machine.apply()
    assert "up@upstream" not in machine.hosts("claude")["plugins"]
    assert not package.exists()


def test_apply_moves_a_machine_from_the_earlier_bridge(machine):
    old = machine.home / ".local/share/agent-plugins/marketplace"
    (old / "plugins/gone").mkdir(parents=True)
    state = machine.home / ".local/state/dotfiles"
    state.mkdir(parents=True)
    (state / "agent-plugin-ownership").write_text("marketplace\tclaude\tdotfiles\t\towned\n")
    machine.apply()
    assert not (machine.home / ".local/share/agent-plugins").exists()
    assert not (state / "agent-plugin-ownership").exists()


def test_plan_changes_nothing(machine):
    machine.run(machine.cli.apply(exclude=("scripts",)))
    output = machine.script("plan").stdout
    assert "claude plugin install code-writing@dotfiles --scope user" in output
    assert not (machine.home / ROOT / "built").exists()
    assert not (machine.home / "claude.json").exists()
    assert not (machine.home / ".local/state").exists()


@pytest.mark.parametrize(
    "table", ["[data.ai.plugin_bridge]\ndefault_hosts = []\n", '[data.ai.plugins.x]\npath = "x"\n']
)
def test_old_configuration_stops_apply(machine, table):
    machine.config.write_text(f"{machine.config.read_text()}\n{table}")
    result = machine.apply(check=False)
    assert result.returncode != 0
    assert "chezmoi init" in result.stderr
    assert not (machine.home / "claude.json").exists()


def test_external_skills_go_to_the_input_folder_of_their_plugin(machine):
    machine.write(
        ".chezmoidata/ai/skills/fixture.toml",
        '[ai.skills.external.fixture]\nplugin = "code-writing"\nurl = "https://example.invalid/fixture.tar.gz"\n'
        f'ref = "{"0" * 40}"\nsha256 = "{"0" * 64}"\n'
        '[ai.skills.external.fixture.skills]\nportable = "present"\ncursor-only = "cursor"\n',
    )
    template = SOURCE_ROOT / ".chezmoiexternals/ai-skills.toml.tmpl"
    targets = tomllib.loads(machine.run(machine.cli.execute_template(file=template)).stdout)
    package = f"{ROOT}/authored/dotfiles/code-writing"
    assert {target for target in targets if target.startswith(package)} == {
        f"{package}/skills/portable",
        f"{package}/cursor/skills/cursor-only",
    }


def test_init_selects_the_upstream_plugins(tmp_path):
    (tmp_path / "source").mkdir()
    shutil.copy2(SOURCE_ROOT / ".chezmoi.toml.tmpl", tmp_path / "source")
    config = tmp_path / "chezmoi.toml"
    cli = ChezmoiCli(source=tmp_path / "source", destination=tmp_path, config=config, no_tty=True)
    result = cli.init().run(env={**os.environ, "CI": "true"})
    assert result.returncode == 0, result.stderr
    plugins = tomllib.loads(config.read_text())["data"]["ai"]["plugins"]
    assert plugins["egm"]["installation_method"] == "chezmoi_external"
    assert plugins["obsidian"]["enabled"] is False
