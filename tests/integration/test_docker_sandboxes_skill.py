import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from test_sbx_command_policy import native_codex_decision

from chezmoi_cli import ChezmoiCli

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
SKILLS_SOURCE = (
    REPO_ROOT / "src/chezmoi/dot_local/share/agent-plugins/marketplace/exact_plugins/exact_agent-workflows/exact_skills"
)
SKILL_DIR = SKILLS_SOURCE / "exact_sbx-sandboxes"
OPENSHELL_SKILL_DIR = SKILLS_SOURCE / "exact_openshell-sandboxes"
REFERENCES_DIR = SKILL_DIR / "exact_references"
TEMPLATES_DIR = SKILL_DIR / "exact_templates"
DEPLOYED_SKILLS = Path(".local/share/agent-plugins/marketplace/plugins/agent-workflows/skills")

ACTIVE_SKILLS = (
    "write-agent-context",
    "feedback-loop",
    "delegating-tasks",
    "sbx-sandboxes",
    "openshell-sandboxes",
)
RETIRED_SKILLS = (
    "sbx-orchestrator",
    "worker-handoff",
    "repo-bootstrap",
    "architect-scoping",
)


@pytest.mark.parametrize(
    "skill_dir",
    [SKILL_DIR, OPENSHELL_SKILL_DIR],
    ids=["sbx-sandboxes", "openshell-sandboxes"],
)
def test_setup_skills_leave_command_approvals_to_central_policy(skill_dir: Path) -> None:
    """Do not grant commands from sandbox skill metadata."""
    metadata = yaml.safe_load((skill_dir / "SKILL.md").read_text(encoding="utf-8").split("---", 2)[1])
    assert "allowed-tools" not in metadata
    assert metadata["name"] == skill_dir.name.removeprefix("exact_")
    assert isinstance(metadata["description"], str) and metadata["description"].strip()


@pytest.fixture(scope="module")
def deployed_setup_skills(tmp_path_factory: pytest.TempPathFactory):
    """Apply one isolated source copy; consumers only read the deployed state."""
    tmp_path = tmp_path_factory.mktemp("setup-skills")
    source = tmp_path / "source"
    shutil.copytree(
        REPO_ROOT / "src/chezmoi",
        source,
        ignore=shutil.ignore_patterns(".chezmoiexternals", ".chezmoiscripts"),
    )
    externals = source / ".chezmoiexternals"
    externals.mkdir()
    shutil.copy2(REPO_ROOT / "src/chezmoi/.chezmoiexternals/ai-plugin-manifests.toml.tmpl", externals)
    destination = tmp_path / "destination"
    (destination / DEPLOYED_SKILLS).mkdir(parents=True)
    cli = ChezmoiCli(
        source=source,
        destination=destination,
        config=tmp_path / "config.toml",
        cache=tmp_path / "cache",
        persistent_state=tmp_path / "state.boltdb",
        no_tty=True,
    )

    def run_chezmoi(invocation) -> str:
        result = invocation.run(env={**os.environ, "CI": "1"}, timeout=60)
        assert result.returncode == 0, result.stderr
        return result.stdout

    exclusions = ("scripts",)
    run_chezmoi(cli.init())
    targets = [str(destination / DEPLOYED_SKILLS)]
    managed = json.loads(run_chezmoi(cli.managed(include="files", exclude=exclusions, format="json", path_style="all")))
    assert str(DEPLOYED_SKILLS / "sbx-sandboxes/SKILL.md") in managed
    assert str(DEPLOYED_SKILLS / "openshell-sandboxes/SKILL.md") in managed
    assert run_chezmoi(cli.diff(*targets, exclude=exclusions, recursive=True))
    run_chezmoi(cli.apply(*targets, exclude=exclusions))
    assert run_chezmoi(cli.diff(*targets, exclude=exclusions, recursive=True)) == ""
    contents = {path: path.read_bytes() for path in (destination / DEPLOYED_SKILLS).rglob("*") if path.is_file()}
    run_chezmoi(cli.apply(*targets, exclude=exclusions))
    assert all(path.read_bytes() == content for path, content in contents.items())
    return destination, cli, run_chezmoi, managed


def test_deployed_setup_skill_discovery_and_local_links(deployed_setup_skills) -> None:
    """Check discovered capabilities, retired removals, rendered files, and local links."""
    destination, cli, run_chezmoi, managed = deployed_setup_skills
    plugins = json.loads(run_chezmoi(cli.execute_template('{{ includeTemplate "ai/authored-plugins" . }}')))
    for host in ("claude", "codex"):
        discovered = set(plugins["agent-workflows"]["skills"][host])
        assert set(ACTIVE_SKILLS) == discovered
        assert not (set(RETIRED_SKILLS) & discovered)

    manifest = json.loads(run_chezmoi(cli.cat(destination / DEPLOYED_SKILLS.parent / ".codex-plugin/plugin.json")))
    capabilities = set(manifest["interface"]["capabilities"])
    assert set(ACTIVE_SKILLS) == capabilities
    assert not (set(RETIRED_SKILLS) & capabilities)

    for retired in RETIRED_SKILLS:
        assert not (destination / DEPLOYED_SKILLS / retired).exists()

    for name in ACTIVE_SKILLS:
        document = destination / DEPLOYED_SKILLS / name / "SKILL.md"
        metadata = yaml.safe_load(document.read_text(encoding="utf-8").split("---", 2)[1])
        assert metadata["name"] == name
        assert "allowed-tools" not in metadata
        entry = managed[str(document.relative_to(destination))]
        source_root = Path(run_chezmoi(cli.source_path()).strip())
        assert Path(entry["sourceAbsolute"]).relative_to(source_root) == (
            SKILLS_SOURCE.relative_to(REPO_ROOT / "src/chezmoi") / f"exact_{name}/SKILL.md"
        )
        assert document.read_text(encoding="utf-8") == run_chezmoi(cli.cat(document))
        for path in document.parent.rglob("*.md"):
            for link in re.findall(r"\[[^\]]+\]\(([^)]+)\)", path.read_text(encoding="utf-8")):
                if "://" in link:
                    continue
                relative, separator, anchor = link.partition("#")
                target = (path.parent / relative).resolve() if relative else path
                assert target.is_relative_to(destination / DEPLOYED_SKILLS)
                assert target.is_file(), f"Broken deployed link in {path}: {link}"
                if separator:
                    headings = re.findall(r"^#+\s+(.+)$", target.read_text(encoding="utf-8"), re.MULTILINE)
                    anchors = {re.sub(r"[^\w -]", "", heading.lower()).replace(" ", "-") for heading in headings}
                    assert anchor in anchors, f"Broken deployed anchor in {path}: {link}"


@pytest.mark.parametrize("tool", ["claude", "codex", "antigravity"])
def test_deployed_setup_approvals_use_central_policy(deployed_setup_skills, tool: str) -> None:
    """Read generated policy, not a skill-owned command allowlist."""
    destination, cli, run_chezmoi, _managed = deployed_setup_skills
    targets = {
        "claude": ".claude/settings.json",
        "codex": ".codex/rules/dotfiles-sbx.rules",
        "antigravity": ".gemini/antigravity-cli/settings.json",
    }
    rendered = run_chezmoi(cli.cat(destination / targets[tool]))
    if tool == "codex":
        policy = destination.parent / "rendered-sbx.rules"
        policy.write_text(rendered, encoding="utf-8")
        assert native_codex_decision([policy], "sbx env exec task -- echo ready")["decision"] == "prompt"
    else:
        permissions = json.loads(rendered)["permissions"]
        rule = "Bash(sbx env exec:*)" if tool == "claude" else "command(sbx env exec)"
        assert rule in permissions["ask"]
        assert rule not in permissions["allow"]


@pytest.mark.parametrize("worker_exit_code", [0, 23], ids=["success", "failure"])
def test_codex_launcher_preserves_guest_arguments_logs_and_exit_code(tmp_path: Path, worker_exit_code: int) -> None:
    """Run the documented shell with fake SBX and Codex processes, not a live sandbox."""
    document = (REFERENCES_DIR / "delegated-runs.md").read_text(encoding="utf-8")
    launchers = re.findall(r"```sh\n(.*?)\n```", document, re.DOTALL)
    assert len(launchers) >= 1
    tools = tmp_path / "host tools"
    tools.mkdir()
    fake_sbx = tools / "sbx"
    fake_sbx.write_text(
        f"#!{sys.executable}\n"
        "import os, sys\n"
        'assert sys.argv[1:7] == ["env", "exec", "--name", os.environ["SBX_SANDBOX_NAME"], '
        'os.environ["SBX_ENVIRONMENT"], "--"]\n'
        'os.environ["SBX_CAPTURED_SANDBOX_NAME"] = sys.argv[4]\n'
        "os.execvpe(sys.argv[7], sys.argv[7:], os.environ)\n"
    )
    fake_sbx.chmod(0o755)
    guest = tmp_path / "guest workspace 'quoted'"
    guest.mkdir()
    executable = guest / "guest codex"
    executable.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "from pathlib import Path\n"
        'Path(os.environ["SBX_CAPTURE"]).write_text(json.dumps({"argv": sys.argv[1:], '
        '"sandbox_name": os.environ["SBX_CAPTURED_SANDBOX_NAME"], '
        '"workdir": str(Path.cwd()), "stdin": sys.stdin.read()}))\n'
        'print("guest stdout")\n'
        'print("guest stderr", file=sys.stderr)\n'
        'sys.exit(int(os.environ["SBX_WORKER_EXIT_CODE"]))\n'
    )
    executable.chmod(0o755)
    capture = tmp_path / "captured.json"
    log = tmp_path / "host log.txt"
    marker = tmp_path / "must-not-exist"
    prompt = f"Keep 'quotes', \"double quotes\", $variables, and newlines.\n$(touch {marker}); exit 91"
    model = "model 'literal' $variable"
    result = subprocess.run(
        ["sh", "-eu", "-c", launchers[0]],
        env={
            **os.environ,
            "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
            "SBX_ENVIRONMENT": "/project with spaces/.sbx/custom.yaml",
            "SBX_SANDBOX_NAME": "parallel-worker-override",
            "CODEX_EXECUTABLE": str(executable),
            "SBX_GUEST_WORKDIR": str(guest),
            "CODEX_MODEL": model,
            "SBX_TASK_PROMPT": prompt,
            "SBX_TASK_LOG": str(log),
            "SBX_CAPTURE": str(capture),
            "SBX_WORKER_EXIT_CODE": str(worker_exit_code),
        },
        input="Host stdin must not reach the guest.\n",
        capture_output=True,
        check=False,
        text=True,
        timeout=10,
    )
    assert result.returncode == worker_exit_code, result.stderr
    evidence = json.loads(capture.read_text())
    assert evidence == {
        "argv": [
            "exec",
            "--model",
            model,
            "--disable",
            "hooks",
            "--dangerously-bypass-approvals-and-sandbox",
            prompt,
        ],
        "sandbox_name": "parallel-worker-override",
        "workdir": str(guest),
        "stdin": "",
    }
    assert not marker.exists()
    assert set(log.read_text().splitlines()) == {"guest stderr", "guest stdout"}


def test_skill_ships_parameterized_direct_mounted_environment_template() -> None:
    """Keep a single parameterized, project-owned, direct-mounted starter template."""
    templates = sorted(path.name for path in TEMPLATES_DIR.iterdir() if path.is_file())
    assert templates == ["sbxenv.yaml"]

    template = yaml.safe_load((TEMPLATES_DIR / "sbxenv.yaml").read_text(encoding="utf-8"))
    assert template["schemaVersion"] == "1"
    assert template["args"]["agent"]["default"] == "codex"
    assert template["agent"] == "${{ env.args.agent }}"
    assert template["workspace"] == {"path": "..", "clone": False}
    assert template["kits"] == ["./kit"]
    assert not {"secrets", "bindings", "registries", "mcp", "additionalWorkspaces"} & set(template)


def test_skill_references_document_boundaries_and_brokerage() -> None:
    """Keep security boundaries, allowlist confirmation, and GitHub App brokerage documented."""
    environments = (REFERENCES_DIR / "environments-and-kits.md").read_text(encoding="utf-8")
    delegated = (REFERENCES_DIR / "delegated-runs.md").read_text(encoding="utf-8")

    for required in ("secrets", "bindings", "registries", "local-command MCP", "kit.allowedSources", "confirmation"):
        assert required in environments
    for required in ("github-app-mint-token", "--refresh 55m", "sbx policy log"):
        assert required in delegated


@pytest.mark.parametrize("skill_dir", [SKILL_DIR, OPENSHELL_SKILL_DIR], ids=["sbx-sandboxes", "openshell-sandboxes"])
def test_skill_has_no_host_managed_guest_customization_paths(skill_dir: Path) -> None:
    """Keep guest contents wholly owned by the consuming repository."""
    prohibited = (
        "optional-host-overlays",
        "personal.sbxenv",
        "shareSkills",
        "skills-kit",
        "codex-kit",
        ".local/share/sbx/personal",
        "tool-cache",
        "sbx.personal",
    )

    for path in skill_dir.rglob("*"):
        if path.is_file():
            content = path.read_text(encoding="utf-8")
            for phrase in prohibited:
                assert phrase not in content, f"Unexpected {phrase!r} in {path}"
