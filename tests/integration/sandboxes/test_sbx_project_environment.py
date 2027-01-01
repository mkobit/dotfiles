import json
import os
import re
import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
KIT_SOURCE = REPO_ROOT / ".sbx" / "kit"
SHARED_KITS_ROOT = REPO_ROOT / "src" / "chezmoi" / "dot_local" / "share" / "sbx-kits"
USER_SBXENV = REPO_ROOT / "src" / "chezmoi" / "dot_sbxenv.yaml"
SHARED_KIT_NAMES = (
    "personal-base",
    "beads",
    "dolt",
    "python",
    "agent-codex",
    "agent-claude",
    "agent-agy",
    "xvfb-electron",
    "chromium-headless",
)


def _packaged_source(tmp_path):
    """Copy only the kit source, without the repository or host workspace."""
    return Path(shutil.copytree(KIT_SOURCE, tmp_path / "kit"))


def test_private_clone_uses_local_mixin_without_docker_io_refs():
    raw_environment = (REPO_ROOT / ".sbx" / "sbxenv.yaml").read_text()
    assert "docker.io/" not in raw_environment
    assert "sbx-kit-codex" not in raw_environment
    environment = yaml.safe_load(raw_environment)
    assert environment["schemaVersion"] == "1"
    assert "name" not in environment
    assert environment["args"]["agent"]["default"] == "codex"
    assert environment["agent"] == "${{ env.args.agent }}"
    assert environment["workspace"]["clone"] is True
    assert environment["workspace"]["path"] == ".."
    assert environment["kits"] == [
        "./kit",
        "../src/chezmoi/dot_local/share/sbx-kits/beads",
        "../src/chezmoi/dot_local/share/sbx-kits/agent-codex",
    ]
    for kit in environment["kits"]:
        assert (REPO_ROOT / ".sbx" / kit / "spec.yaml").is_file()
    assert "sandboxOptions" not in environment


def test_user_sbxenv_mounts_no_host_files_and_uses_deployed_kits():
    environment = yaml.safe_load(USER_SBXENV.read_text(encoding="utf-8"))
    assert "workspace" not in environment
    assert environment["kits"]
    for kit in environment["kits"]:
        prefix, name = kit.rsplit("/", 1)
        assert prefix == "${{ env.fileDir }}/.local/share/sbx-kits"
        for agent in environment["args"]["agent"]["pattern"].split("|"):
            assert (SHARED_KITS_ROOT / name.replace("${{ env.args.agent }}", agent) / "spec.yaml").is_file()


@pytest.mark.parametrize("kit_name", SHARED_KIT_NAMES)
def test_reusable_v3_mixins_follow_scratch_and_security_invariants(kit_name):
    kit_dir = SHARED_KITS_ROOT / kit_name
    spec_text = (kit_dir / "spec.yaml").read_text(encoding="utf-8")
    spec = yaml.safe_load(spec_text)
    assert spec["schemaVersion"] == "3"
    assert spec["kind"] == "mixin"
    assert "sandbox" not in spec
    assert ".pem" not in spec_text

    if "dockerfile" in spec:
        recipe = (kit_dir / spec["dockerfile"]).read_text(encoding="utf-8")
        assert ".pem" not in recipe
        from_lines = [line.strip() for line in recipe.splitlines() if line.strip().startswith("FROM ")]
        assert from_lines[-1] == "FROM scratch"
        assert not re.search(r"^(ENTRYPOINT|CMD|USER|WORKDIR)\b", recipe, re.MULTILINE)

    capabilities = {item["type"]: item["config"] for item in spec.get("capabilities", [])}
    assert "com.docker.sandbox/sbx@1" not in capabilities
    if "com.docker.sandbox/lifecycle@1" in capabilities:
        assert "interactive" not in capabilities["com.docker.sandbox/lifecycle@1"]

    for script in sorted(kit_dir.glob("*.sh")):
        script_text = script.read_text(encoding="utf-8")
        assert ".pem" not in script_text
        if "apt-get install" in script_text:
            assert 'Dpkg::Options::="--force-confdef"' in script_text
            assert 'Dpkg::Options::="--force-confold"' in script_text
        parsed = subprocess.run(["sh", "-n", str(script)], capture_output=True, text=True, check=False)
        assert parsed.returncode == 0, f"{script.name}: {parsed.stderr}"


def test_only_the_python_kit_adds_pypi_access():
    pypi = {"pypi.org", "files.pythonhosted.org"}
    for name in SHARED_KIT_NAMES:
        spec = yaml.safe_load((SHARED_KITS_ROOT / name / "spec.yaml").read_text(encoding="utf-8"))
        policies = [c["config"] for c in spec.get("capabilities", []) if "network-policy" in c["type"]]
        hosts = {host for policy in policies for phase in policy.values() for host in phase["allow"]}
        assert hosts & pypi == (pypi if name == "python" else set()), name


def test_agent_codex_kit_turns_off_usage_events_without_new_access():
    kit_dir = SHARED_KITS_ROOT / "agent-codex"
    spec = yaml.safe_load((kit_dir / "spec.yaml").read_text(encoding="utf-8"))
    config = tomllib.loads((kit_dir / "config.toml").read_text(encoding="utf-8"))
    assert "capabilities" not in spec
    assert config["analytics"]["enabled"] is False
    assert config["feedback"]["enabled"] is False
    assert config["features"]["statsig_gates"] is False


def test_personal_base_mixin_prestages_tools_and_appends_path_safely():
    kit_dir = SHARED_KITS_ROOT / "personal-base"
    recipe = (kit_dir / "Dockerfile").read_text(encoding="utf-8")
    local = (KIT_SOURCE / "Dockerfile").read_text()
    for tool in ("MISE", "CHEZMOI"):
        pin = re.search(rf"^ARG {tool}_VERSION=\d+\.\d+\.\d+$", local, re.MULTILINE)
        assert pin and pin[0] in recipe.splitlines()
    for dockerfile in (recipe, local):
        assert "mise@${MISE_VERSION}" in dockerfile
        assert "21 days ago" in dockerfile
    assert "mise install chezmoi@${CHEZMOI_VERSION}" in recipe
    assert "mise which --tool chezmoi@${CHEZMOI_VERSION} chezmoi" in recipe
    assert "COPY 10-personal-base.sh /etc/profile.d/10-personal-base.sh" in recipe

    install_text = (kit_dir / "install.sh").read_text(encoding="utf-8")
    for pkg in ("git", "gh", "gnupg", "unzip", "zip", "xz-utils", "tar", "gzip"):
        assert pkg in install_text

    profile_script = kit_dir / "10-personal-base.sh"
    result = subprocess.run(
        ["/bin/sh", "-c", f'. "{profile_script}"; . "{profile_script}"; printf "%s" "$PATH"'],
        env={"PATH": "/custom/bin:/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=False,
        timeout=10,
    )
    assert result.returncode == 0, result.stderr
    entries = result.stdout.split(":")
    assert entries[:3] == ["/custom/bin", "/usr/bin", "/bin"]
    assert entries.count("/home/agent/.local/bin") == 1
    assert entries.count("/home/agent/.local/share/mise/shims") == 1


def test_kit_runtimes_match_the_global_catalog():
    recipe = (KIT_SOURCE / "Dockerfile").read_text()
    catalog = REPO_ROOT / "src/chezmoi/.chezmoidata/mise_global_tools.toml"
    tools = tomllib.loads(catalog.read_text())["mise"]["global_tools"]
    for tool in ("python", "uv"):
        assert f"ARG {tool.upper()}_VERSION={tools[tool]['version']}" in recipe.splitlines()
    assert "/installs/python/${PYTHON_VERSION}/bin/python3" in recipe


@pytest.mark.parametrize("name", ["beads", "dolt"])
@pytest.mark.parametrize("arch", ["amd64", "arm64"])
def test_kit_reads_the_archive_pin(name, arch):
    directory = SHARED_KITS_ROOT / name
    recipe = (directory / "Dockerfile").read_text()
    assert f"COPY {name}.toml /tmp/pin.toml" in recipe
    pin = tomllib.loads((directory / f"{name}.toml").read_text())["bin"][name]
    assert re.fullmatch(r"\d+\.\d+\.\d+", pin["version"])
    script = recipe[recipe.index("arch=") : recipe.index("    && curl")].replace("/tmp/pin.toml", f"{name}.toml")
    result = subprocess.run(
        ["sh", "-c", script + ' && echo "$archive $sha"'],
        cwd=directory,
        env={"TARGETARCH": arch},
        capture_output=True,
        text=True,
        check=True,
    )
    release = pin["github_releases"]
    archive = release["filename_format"].format(version=pin["version"], arch=arch)
    assert result.stdout.strip() == f"{archive} {release['checksums'][f'linux_{arch}']}"


def test_beads_mixin_prestages_pinned_bd_binary():
    kit_dir = SHARED_KITS_ROOT / "beads"
    recipe = (kit_dir / "Dockerfile").read_text(encoding="utf-8")
    with (REPO_ROOT / ".mise" / "config.toml").open("rb") as config:
        host_version = tomllib.load(config)["tools"]["github:gastownhall/beads"]
    pin = tomllib.loads((kit_dir / "beads.toml").read_text())["bin"]["beads"]
    lock = tomllib.loads((REPO_ROOT / ".mise/mise.lock").read_text())["tools"]["github:gastownhall/beads"][0]
    assert pin["version"] == host_version == lock["version"]
    for arch, platform in (("amd64", "x64"), ("arm64", "arm64")):
        sha = pin["github_releases"]["checksums"][f"linux_{arch}"]
        assert lock[f"platforms.linux-{platform}"]["checksum"] == f"sha256:{sha}"
    assert "beads_${BEADS_VERSION}_linux_${arch}.tar.gz" in recipe
    assert "gastownhall/beads" in recipe
    assert "sha256sum -c -" in recipe
    assert "COPY --from=builder --chown=1000:1000 /home/agent/.local/bin/bd /home/agent/.local/bin/bd" in recipe


def test_beads_mixin_sends_ssh_github_remotes_through_https():
    kit_dir = SHARED_KITS_ROOT / "beads"
    assert "COPY gitconfig /etc/gitconfig" in (kit_dir / "Dockerfile").read_text(encoding="utf-8").splitlines()
    result = subprocess.run(
        ["git", "ls-remote", "--get-url", "ssh://git@github.com/owner/repo.git"],
        env={
            "PATH": os.environ["PATH"],
            "GIT_CONFIG_SYSTEM": str(kit_dir / "gitconfig"),
            "GIT_CONFIG_GLOBAL": "/dev/null",
        },
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.strip() == "https://github.com/owner/repo.git"


def test_beads_mixin_turns_off_usage_metrics():
    kit_dir = SHARED_KITS_ROOT / "beads"
    recipe = (kit_dir / "Dockerfile").read_text(encoding="utf-8")
    assert "bd-config.yaml /home/agent/.config/bd/config.yaml" in recipe
    assert yaml.safe_load((kit_dir / "bd-config.yaml").read_text(encoding="utf-8")) == {"metrics": {"disabled": True}}


def test_dolt_mixin_prestages_pinned_dolt_binary():
    kit_dir = SHARED_KITS_ROOT / "dolt"
    recipe = (kit_dir / "Dockerfile").read_text(encoding="utf-8")
    assert "releases/download/v${DOLT_VERSION}/" in recipe
    assert "dolthub/dolt" in recipe
    assert "sha256sum -c -" in recipe
    assert "COPY --from=builder --chown=1000:1000 /home/agent/.local/bin/dolt /home/agent/.local/bin/dolt" in recipe


def test_xvfb_electron_mixin_configures_display_startup_and_obsidian_egress():
    kit_dir = SHARED_KITS_ROOT / "xvfb-electron"
    spec = yaml.safe_load((kit_dir / "spec.yaml").read_text(encoding="utf-8"))
    capabilities = {item["type"]: item["config"] for item in spec["capabilities"]}
    network = capabilities["com.docker.sandbox/network-policy@1"]
    assert "releases.obsidian.md" in network["runtime"]["allow"]
    lifecycle = capabilities["com.docker.sandbox/lifecycle@1"]
    assert any(hook.get("background") is True for hook in lifecycle["startup"])

    install_text = (kit_dir / "install.sh").read_text(encoding="utf-8")
    for pkg in ("xvfb", "fluxbox", "x11vnc", "novnc", "websockify"):
        assert pkg in install_text
    profile_text = (kit_dir / "20-xvfb-electron.sh").read_text(encoding="utf-8")
    assert "DISPLAY" in profile_text and ":99" in profile_text


def test_chromium_headless_mixin_prestages_shell_and_egress():
    kit_dir = SHARED_KITS_ROOT / "chromium-headless"
    spec = yaml.safe_load((kit_dir / "spec.yaml").read_text(encoding="utf-8"))
    capabilities = {item["type"]: item["config"] for item in spec["capabilities"]}
    network = capabilities["com.docker.sandbox/network-policy@1"]
    assert "storage.googleapis.com" in network["runtime"]["allow"]

    recipe = (kit_dir / "Dockerfile").read_text(encoding="utf-8")
    assert "chrome-headless-shell" in recipe
    assert "COPY 20-chromium-headless.sh /etc/profile.d/20-chromium-headless.sh" in recipe
    profile_text = (kit_dir / "20-chromium-headless.sh").read_text(encoding="utf-8")
    assert "BUN_CHROME_PATH" in profile_text
    install_text = (kit_dir / "install.sh").read_text(encoding="utf-8")
    assert "xvfb" in install_text


def test_local_kit_packages_its_bootstrap(tmp_path):
    package = _packaged_source(tmp_path)
    spec_text = (package / "spec.yaml").read_text()
    spec = yaml.safe_load(spec_text)
    assert spec["schemaVersion"] == "3"
    assert spec["kind"] == "mixin"
    assert "sandbox" not in spec
    assert "github-app.pem" not in spec_text
    recipe = (package / spec["dockerfile"]).read_text()
    from_lines = [line.strip() for line in recipe.splitlines() if line.strip().startswith("FROM ")]
    assert from_lines[-1] == "FROM scratch"
    assert not re.search(r"^(ENTRYPOINT|CMD|USER|WORKDIR)\b", recipe, re.MULTILINE)
    assert "beads" not in recipe
    assert "COPY install.sh /opt/dotfiles/install.sh" in recipe
    capabilities = {item["type"]: item["config"] for item in spec["capabilities"]}
    lifecycle = capabilities["com.docker.sandbox/lifecycle@1"]
    assert "interactive" not in lifecycle
    assert "com.docker.sandbox/sbx@1" not in capabilities
    for hook in lifecycle["install"]:
        command = hook["command"]
        assert command[:2] == ["sh", "/opt/dotfiles/install.sh"]
        if command[-1] == "project":
            assert "WORKSPACE_DIR" in hook["env"]
    install_text = (package / "install.sh").read_text()
    parsed = subprocess.run(["sh", "-n", str(package / "install.sh")], capture_output=True, text=True, check=False)
    assert parsed.returncode == 0, parsed.stderr
    assert "$WORKSPACE_DIR/.sbx" not in install_text
    assert "github-app.pem" not in install_text
    assert "beads" not in install_text
    assert not re.search(r"\bbd\b", install_text)
    assert "npm" not in install_text
    assert "mise install" not in install_text


@pytest.mark.parametrize("shell", ["/bin/sh", "/bin/bash"])
@pytest.mark.parametrize(
    ("phase", "message"),
    [
        ("project", "The private guest workspace is required"),
        ("unknown", "Expected system or project installation phase"),
        ("", "Expected system or project installation phase"),
    ],
)
def test_packaged_bootstrap_rejects_invalid_input_without_side_effects(tmp_path, shell, phase, message):
    package = _packaged_source(tmp_path)
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    rejected = subprocess.run(
        [shell, str(package / "install.sh"), phase],
        cwd=workspace,
        env={"PATH": ""},
        capture_output=True,
        text=True,
        check=False,
        timeout=10,
    )
    assert rejected.returncode != 0
    assert message in rejected.stderr
    assert not list(workspace.iterdir())


@pytest.mark.parametrize("shell", ["/bin/sh", "/bin/bash"])
def test_project_phase_trusts_mise_and_syncs_frozen_dependencies(tmp_path, shell):
    package = _packaged_source(tmp_path)
    workspace = tmp_path / "workspace"
    (workspace / ".git").mkdir(parents=True)
    (workspace / "uv.lock").write_text("", encoding="utf-8")
    binaries = tmp_path / "bin"
    binaries.mkdir()
    calls = tmp_path / "calls.log"

    mise = binaries / "mise"
    mise.write_text('#!/bin/sh\nprintf "mise %s\\n" "$*" >> "$CALLS_LOG"\n', encoding="utf-8")
    mise.chmod(0o755)
    for tool in ("chezmoi", "python3", "git", "gh", "gpg"):
        stub = binaries / tool
        stub.write_text(f'#!/bin/sh\nprintf "{tool} %s\\n" "$*" >> "$CALLS_LOG"\n', encoding="utf-8")
        stub.chmod(0o755)

    result = subprocess.run(
        [shell, str(package / "install.sh"), "project"],
        env={"PATH": str(binaries), "WORKSPACE_DIR": str(workspace), "CALLS_LOG": str(calls)},
        capture_output=True,
        text=True,
        check=False,
        timeout=10,
    )
    assert result.returncode == 0, result.stderr
    recorded = calls.read_text(encoding="utf-8").splitlines()
    assert recorded[0] == "mise trust .mise/config.toml"
    assert recorded[1] == "mise exec -- uv sync --frozen"
    assert not any(line.startswith("bd ") for line in recorded)


@pytest.mark.parametrize(
    "value", ["mkobit/dotfiles; true", "$(id)/dotfiles", "mkobit/dotfiles --profile author", "a/b\nid"]
)
def test_user_sbxenv_rejects_unsafe_values_for_the_host_token_command(value: str) -> None:
    user = yaml.safe_load(USER_SBXENV.read_text(encoding="utf-8"))
    used = re.findall(r"env\.args\.(\w+)", user["secrets"]["github"]["command"])
    assert used
    for name in used:
        assert not re.fullmatch(user["args"][name]["pattern"], value)


def test_repository_sbxenv_selects_this_repository():
    user = yaml.safe_load(USER_SBXENV.read_text(encoding="utf-8"))
    repository = yaml.safe_load((REPO_ROOT / "sbxenv.yaml").read_text(encoding="utf-8"))
    assert repository["args"]["repo"]["default"] == "mkobit/dotfiles"
    assert re.fullmatch(user["args"]["repo"]["pattern"], repository["args"]["repo"]["default"])


def test_only_an_agy_sandbox_gets_the_google_login(tmp_path: Path) -> None:
    environment = yaml.safe_load(USER_SBXENV.read_text(encoding="utf-8"))
    login = tmp_path / ".gemini/antigravity-cli/antigravity-oauth-token"
    login.parent.mkdir(parents=True)
    login.write_text('{"token": {"access_token": "short-lived", "refresh_token": "long-lived"}}')
    for agent in environment["args"]["agent"]["pattern"].split("|"):
        command = environment["secrets"]["agy"]["command"].replace("${{ env.args.agent }}", agent)
        result = subprocess.run(
            ["sh", "-c", command],
            env={"PATH": os.environ["PATH"], "HOME": str(tmp_path)},
            capture_output=True,
            text=True,
            check=False,
            timeout=20,
        )
        assert result.stdout.strip() == ("short-lived" if agent == "agy" else "")


def test_agy_token_goes_only_to_the_approved_hosts() -> None:
    environment = yaml.safe_load(USER_SBXENV.read_text(encoding="utf-8"))
    kit = SHARED_KITS_ROOT / "agent-agy"
    spec = yaml.safe_load((kit / "spec.yaml").read_text(encoding="utf-8"))
    (credential,) = [c["config"] for c in spec["capabilities"] if "credential" in c["type"]]
    injected = {rule["domain"] for rule in credential["apiKey"]["inject"]}
    assert injected == {"daily-cloudcode-pa.googleapis.com", "www.googleapis.com"}
    assert set(environment["bindings"]["agy"]["apiKey"]["domains"]) == injected
    assert json.loads((kit / "antigravity-oauth-token").read_text())["token"]["access_token"] == "proxy-managed"


@pytest.mark.parametrize("agent", ["codex", "claude", "agy"])
def test_user_sbxenv_gives_the_task_to_the_selected_agent_unchanged(tmp_path: Path, agent: str) -> None:
    task = 'fix "a" $HOME `id`; $(id)\n--second line'
    (tmp_path / "repo").mkdir()
    for name in ("codex", "claude", "agy"):
        fake = tmp_path / name
        fake.write_text(f'#!/bin/sh\nfor arg; do printf "%s\\0" "$arg"; done >"{tmp_path}/{name}.args"\nexit 3\n')
        fake.chmod(0o755)
    environment = yaml.safe_load(USER_SBXENV.read_text(encoding="utf-8"))
    result = subprocess.run(
        [*environment["entrypoint"], task],
        env={
            "PATH": f"{tmp_path}:/usr/bin:/bin",
            "HOME": str(tmp_path),
            "SANDBOX_NAME": "test",
            "AGENT": agent,
            "MODEL": "default",
            "EFFORT": "medium",
            "REPO": "owner/name",
        },
        capture_output=True,
        text=True,
        check=False,
        timeout=20,
    )
    assert result.returncode == 3, result.stderr
    assert task in (tmp_path / f"{agent}.args").read_text().split("\0")
    assert len(list(tmp_path.glob("*.args"))) == 1
