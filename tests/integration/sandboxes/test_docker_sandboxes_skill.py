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

REPO_ROOT = Path(__file__).resolve().parents[3]
SKILLS_SOURCE = REPO_ROOT / "src/chezmoi/.ai-authored/dotfiles/agent-workflows/skills"
SKILL_DIR = SKILLS_SOURCE / "sbx-sandboxes"
REFERENCES_DIR = SKILL_DIR / "references"
TEMPLATES_DIR = SKILL_DIR / "templates"
BUILT_SKILLS = Path("claude/dotfiles/plugins/agent-workflows/skills")

RETIRED_SKILLS = (
    "sbx-orchestrator",
    "worker-handoff",
    "repo-bootstrap",
    "architect-scoping",
)


def test_setup_skill_leaves_command_approvals_to_central_policy() -> None:
    """Do not grant commands from sandbox skill metadata."""
    metadata = yaml.safe_load((SKILL_DIR / "SKILL.md").read_text(encoding="utf-8").split("---", 2)[1])
    assert "allowed-tools" not in metadata
    assert metadata["name"] == "sbx-sandboxes"
    assert isinstance(metadata["description"], str) and metadata["description"].strip()


@pytest.fixture(scope="module")
def setup_skills(tmp_path_factory: pytest.TempPathFactory):
    """Build the skills from one isolated source copy; consumers only read the result."""
    tmp_path = tmp_path_factory.mktemp("setup-skills")
    source = tmp_path / "source"
    shutil.copytree(
        REPO_ROOT / "src/chezmoi",
        source,
        ignore=shutil.ignore_patterns(".chezmoiexternals", ".chezmoiscripts"),
    )
    destination = tmp_path / "destination"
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

    run_chezmoi(cli.init())
    catalog = tmp_path / "catalog.json"
    template = (
        '{{ range .ai.plugins }}{{ $_ := unset . "installation_method" }}{{ end }}{{ includeTemplate "ai/catalog" . }}'
    )
    catalog.write_text(run_chezmoi(cli.execute_template(template)), encoding="utf-8")
    (tmp_path / "sources").mkdir()
    build = [sys.executable, "-B", "-m", "ai_content", "build", "--catalog", str(catalog)]
    build += ["--sources", str(tmp_path / "sources"), "--authored", str(source / ".ai-authored")]
    result = subprocess.run(
        [*build, "--output", str(tmp_path / "built")],
        env={**os.environ, "PYTHONPATH": str(REPO_ROOT / "src/python/ai_content")},
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return destination, cli, run_chezmoi, tmp_path / "built" / BUILT_SKILLS


def test_built_setup_skill_discovery_and_local_links(setup_skills) -> None:
    """Check discovered capabilities, retired removals, rendered files, and local links."""
    *_, skills = setup_skills
    documents = {path.parent.name: path for path in skills.glob("*/SKILL.md")}
    assert documents.keys() == {path.parent.name for path in SKILLS_SOURCE.glob("*/SKILL.md*")}
    assert documents.keys() == {path.name for path in skills.iterdir()}
    assert not documents.keys() & set(RETIRED_SKILLS)

    for name, document in documents.items():
        metadata = yaml.safe_load(document.read_text(encoding="utf-8").split("---", 2)[1])
        assert metadata["name"] == name
        assert "allowed-tools" not in metadata
        for path in document.parent.rglob("*.md"):
            for link in re.findall(r"\[[^\]]+\]\(([^)]+)\)", path.read_text(encoding="utf-8")):
                if "://" in link:
                    continue
                relative, separator, anchor = link.partition("#")
                target = (path.parent / relative).resolve() if relative else path
                assert target.is_relative_to(skills.resolve())
                assert target.is_file(), f"Broken built link in {path}: {link}"
                if separator:
                    headings = re.findall(r"^#+\s+(.+)$", target.read_text(encoding="utf-8"), re.MULTILINE)
                    anchors = {re.sub(r"[^\w -]", "", heading.lower()).replace(" ", "-") for heading in headings}
                    assert anchor in anchors, f"Broken built anchor in {path}: {link}"


@pytest.mark.parametrize("tool", ["claude", "codex", "antigravity"])
def test_deployed_setup_approvals_use_central_policy(setup_skills, tool: str) -> None:
    """Read generated policy, not a skill-owned command allowlist."""
    destination, cli, run_chezmoi, _skills = setup_skills
    targets = {
        "claude": ".claude/settings.json",
        "codex": ".codex/rules/dotfiles-sbx.rules",
        "antigravity": ".gemini/antigravity-cli/settings.json",
    }
    rendered = run_chezmoi(cli.cat(destination / targets[tool]))
    if tool == "codex":
        policy = destination.parent / "rendered-sbx.rules"
        policy.write_text(rendered, encoding="utf-8")
        assert native_codex_decision([policy], "sbx env run task")["decision"] == "prompt"
        assert native_codex_decision([policy], "sbx env exec task -- echo ready")["decision"] == "allow"
    else:
        permissions = json.loads(rendered)["permissions"]
        prompted, allowed = (
            ("Bash(sbx env run:*)", "Bash(sbx env exec:*)")
            if tool == "claude"
            else ("command(sbx env run)", "command(sbx env exec)")
        )
        assert prompted in permissions["ask"]
        assert prompted not in permissions["allow"]
        assert allowed in permissions["allow"]
        assert allowed not in permissions["ask"]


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


def test_skill_ships_parameterized_private_clone_environment_template() -> None:
    """Keep a single parameterized, project-owned, private-clone starter template."""
    templates = sorted(path.name for path in TEMPLATES_DIR.iterdir() if path.is_file())
    assert templates == ["sbxenv.yaml"]

    template = yaml.safe_load((TEMPLATES_DIR / "sbxenv.yaml").read_text(encoding="utf-8"))
    assert template["schemaVersion"] == "1"
    assert template["args"]["agent"]["default"] == "codex"
    assert template["agent"] == "${{ env.args.agent }}"
    assert template["workspace"] == {"path": "..", "clone": True}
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


def test_skill_has_no_host_managed_guest_customization_paths() -> None:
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

    for path in SKILL_DIR.rglob("*"):
        if path.is_file():
            content = path.read_text(encoding="utf-8")
            for phrase in prohibited:
                assert phrase not in content, f"Unexpected {phrase!r} in {path}"
