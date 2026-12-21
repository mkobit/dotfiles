import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
KIT_SOURCE = REPO_ROOT / ".sbx" / "kit"


def _packaged_source(tmp_path):
    """Copy only the kit source, without the repository or host workspace."""
    return Path(shutil.copytree(KIT_SOURCE, tmp_path / "kit"))


def test_private_clone_uses_local_mixin_without_docker_io_refs():
    raw_environment = (REPO_ROOT / ".sbx" / "sbxenv.yaml").read_text()
    assert "docker.io/" not in raw_environment
    assert "sbx-kit-codex" not in raw_environment
    environment = yaml.safe_load(raw_environment)
    assert environment["workspace"]["clone"] is True
    assert environment["workspace"]["path"] == ".."
    assert environment["agent"] in {"codex", "claude"}
    assert environment["kits"] == ["./kit"]
    assert "sandboxOptions" not in environment


def test_local_kit_packages_its_bootstrap(tmp_path):
    package = _packaged_source(tmp_path)
    spec_text = (package / "spec.yaml").read_text()
    spec = yaml.safe_load(spec_text)
    assert spec["schemaVersion"] == "3"
    assert spec["kind"] == "mixin"
    assert "sandbox" not in spec
    assert "github-app.pem" not in spec_text
    recipe = (package / spec["dockerfile"]).read_text()
    assert "FROM scratch" in recipe
    assert not re.search(r"^(ENTRYPOINT|CMD|USER|WORKDIR)\b", recipe, re.MULTILINE)
    capabilities = {item["type"]: item["config"] for item in spec["capabilities"]}
    lifecycle = capabilities["com.docker.sandbox/lifecycle@1"]
    assert "interactive" not in lifecycle
    assert "com.docker.sandbox/sbx@1" not in capabilities
    for hook in lifecycle["install"]:
        command = hook["command"]
        assert command[:2] == ["sh", "/opt/dotfiles/install.sh"]
        assert "COPY install.sh /opt/dotfiles/install.sh" in recipe
        if command[-1] == "project":
            assert "WORKSPACE_DIR" in hook["env"]
    install_text = (package / "install.sh").read_text()
    parsed = subprocess.run(["sh", "-n", str(package / "install.sh")], capture_output=True, text=True, check=False)
    assert parsed.returncode == 0, parsed.stderr
    assert "$WORKSPACE_DIR/.sbx" not in install_text
    assert "github-app.pem" not in install_text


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
def test_project_bootstrap_selects_a_release_old_enough_for_npm(tmp_path, shell):
    package = _packaged_source(tmp_path)
    binaries = tmp_path / "bin"
    binaries.mkdir()
    arguments = tmp_path / "npm-arguments"
    npm = binaries / "npm"
    npm.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > "$NPM_ARGUMENTS"\nexit 73\n')
    npm.chmod(0o755)
    date = binaries / "date"
    date.write_text(
        '#!/bin/sh\n[ "$*" = "-u -d 21 days ago +%Y-%m-%dT%H:%M:%SZ" ] || exit 2\nprintf "%s\\n" 2026-11-30T20:33:01Z\n'
    )
    date.chmod(0o755)
    result = subprocess.run(
        [shell, str(package / "install.sh"), "project"],
        env={"PATH": str(binaries), "WORKSPACE_DIR": str(tmp_path), "NPM_ARGUMENTS": str(arguments)},
        capture_output=True,
        text=True,
        check=False,
        timeout=10,
    )
    assert result.returncode == 73, result.stderr
    requested = arguments.read_text().splitlines()
    assert "--before=2026-11-30T20:33:01Z" in requested
    # npm publication dates, not the release dates in the version names.
    published = {
        "mise@2026.11.14": "2026-11-24T11:04:26.860Z",
        "mise@2026.11.15": "2026-11-29T15:42:50.430Z",
    }
    selected = next(argument for argument in requested if argument.startswith("mise@"))
    assert published[selected] < "2026-11-30T20:33:01Z"
