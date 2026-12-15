"""Chezmoi integration for the OpenShell MicroVM gateway."""

import hashlib
import json
import os
import shutil
import string
import subprocess
import tomllib
from pathlib import Path
from stat import S_IMODE

import pytest

from chezmoi_cli import ChezmoiCli

REPO_ROOT = Path(__file__).resolve().parents[2]
CHEZMOI_SOURCE = REPO_ROOT / "src" / "chezmoi"
BINS_EXTERNAL_TEMPLATE = CHEZMOI_SOURCE / "dot_local/bin/.chezmoiexternals/bins.toml.tmpl"
OPENSHELL_DATA = CHEZMOI_SOURCE / ".chezmoidata/bin/openshell.toml"
OPENSHELL_IMAGE_SCRIPT = CHEZMOI_SOURCE / "run_onchange_after_openshell_image.sh.tmpl"
OPENSHELL_DOCKERFILE = REPO_ROOT / "src/openshell/images/shared/Dockerfile"
OPENSHELL_SANDBOX_CONFIG = REPO_ROOT / "src/openshell/images/shared/sandbox-chezmoi.toml"
MICROVM_TARGETS = {
    ".config/openshell/microvm-gateway.toml",
    ".config/systemd/user/openshell-microvm.service",
}
MICROVM_BINARY_NAMES = ("openshell-gateway", "openshell-driver-vm")
WSL_KERNEL = "5.15.0-microsoft-standard-WSL2"
LINUX_KERNEL = "6.12.0-generic"


def _chezmoi_cli(
    destination: Path,
    *,
    source: Path = REPO_ROOT,
    persistent_state: Path | None = None,
) -> ChezmoiCli:
    chezmoi = shutil.which("chezmoi")
    assert chezmoi is not None
    return ChezmoiCli(
        executable=chezmoi,
        config="/dev/null",
        config_format="toml",
        source=source,
        no_tty=True,
        destination=destination,
        persistent_state=persistent_state,
    )


def _run_chezmoi(
    invocation,
    *,
    path: str = os.defpath,
    extra_env: dict[str, str] | None = None,
) -> str:
    env = {k: v for k, v in os.environ.items() if k != "OPENSHELL_REBUILD_IMAGE"}
    env.update({"CI": "1", "PATH": path})
    if extra_env:
        env.update(extra_env)
    result = invocation.run(env=env, timeout=15)
    assert result.returncode == 0, result.stderr
    return result.stdout


def _platform(system: str, arch: str, osrelease: str) -> dict[str, object]:
    return {"os": system, "arch": arch, "kernel": {"osrelease": osrelease}}


@pytest.mark.parametrize(
    ("system", "arch", "osrelease", "has_wslpath", "enabled"),
    [
        pytest.param("linux", "amd64", WSL_KERNEL, True, True, id="wsl2-amd64"),
        pytest.param("linux", "arm64", WSL_KERNEL, True, False, id="wsl2-arm64"),
        pytest.param("linux", "amd64", "4.4.0-19041-Microsoft", True, False, id="wsl1-amd64"),
        pytest.param("linux", "amd64", WSL_KERNEL, False, False, id="wsl2-without-wslpath"),
        pytest.param("linux", "amd64", LINUX_KERNEL, True, False, id="native-linux"),
        pytest.param("darwin", "arm64", "", True, False, id="macos"),
    ],
)
def test_init_selects_microvm_on_wsl2_amd64(
    tmp_path: Path, system: str, arch: str, osrelease: str, *, has_wslpath: bool, enabled: bool
) -> None:
    stubs = {"sw_vers": "15.7.1"}
    if has_wslpath:
        stubs["wslpath"] = "/mnt/c/Users/example"
    for name, output in stubs.items():
        stub = tmp_path / name
        stub.write_text(f"#!/bin/sh\nprintf '%s\\n' '{output}'\n", encoding="utf-8")
        stub.chmod(0o755)

    rendered = _run_chezmoi(
        _chezmoi_cli(tmp_path).execute_template(
            file=CHEZMOI_SOURCE / ".chezmoi.toml.tmpl",
            init=True,
            override_data={"chezmoi": _platform(system, arch, osrelease)},
        ),
        path=str(tmp_path),
    )
    assert tomllib.loads(rendered)["data"]["local"]["bin"]["openshell"].get("microvm", False) is enabled


MICROVM_CASES = [
    pytest.param(
        ("amd64", WSL_KERNEL, {"installation_method": "github_releases", "microvm": True}, True),
        id="enabled",
    ),
    pytest.param(
        ("amd64", WSL_KERNEL, {"installation_method": "github_releases", "microvm": False}, False),
        id="disabled",
    ),
    pytest.param(
        ("amd64", WSL_KERNEL, {"installation_method": "github_releases"}, False),
        id="missing-option",
    ),
    pytest.param(
        ("amd64", WSL_KERNEL, {"installation_method": "none", "microvm": True}, False),
        id="parent-disabled",
    ),
    pytest.param(
        ("arm64", WSL_KERNEL, {"installation_method": "github_releases", "microvm": True}, False),
        id="unsupported-architecture",
    ),
    pytest.param(
        ("amd64", LINUX_KERNEL, {"installation_method": "github_releases", "microvm": True}, True),
        id="native-linux",
    ),
]


@pytest.fixture(params=MICROVM_CASES)
def microvm_case(request: pytest.FixtureRequest) -> tuple[str, bool]:
    arch, osrelease, openshell, enabled = request.param
    override = json.dumps(
        {
            "chezmoi": _platform("linux", arch, osrelease),
            "local": {"bin": {"openshell": openshell}},
        }
    )
    return override, enabled


def _load_microvm_catalog() -> tuple[str, dict[str, str]]:
    data = tomllib.loads(OPENSHELL_DATA.read_text(encoding="utf-8"))
    microvm = data["bin"]["openshell"]["microvm"]
    version = microvm["version"]
    checksums = {name: microvm["releases"][name]["checksums"]["linux_amd64"] for name in MICROVM_BINARY_NAMES}
    return version, checksums


def test_microvm_binary_downloads(
    tmp_path: Path,
    microvm_case: tuple[str, bool],
) -> None:
    override, enabled = microvm_case
    version, microvm_binaries = _load_microvm_catalog()
    externals = tomllib.loads(
        _run_chezmoi(_chezmoi_cli(tmp_path).execute_template(file=BINS_EXTERNAL_TEMPLATE, override_data=override))
    )
    assert microvm_binaries.keys() & externals.keys() == (microvm_binaries.keys() if enabled else set())
    if enabled:
        for name, checksum in microvm_binaries.items():
            assert len(checksum) == 64
            assert all(ch in string.hexdigits for ch in checksum)
            entry = externals[name]
            assert entry["type"] == "archive-file"
            assert entry["executable"] is True
            assert entry["path"] == name
            assert entry["url"].endswith(f"/v{version}/{name}-x86_64-unknown-linux-gnu.tar.gz")
            assert entry["checksum"]["sha256"] == checksum


def test_microvm_managed_targets(tmp_path: Path, microvm_case: tuple[str, bool]) -> None:
    override, enabled = microvm_case
    source = tmp_path / "source"
    # Keep the local source entries and skip unrelated external downloads.
    shutil.copytree(CHEZMOI_SOURCE, source, ignore=shutil.ignore_patterns(".chezmoiexternals"))
    cli = _chezmoi_cli(tmp_path, source=source, persistent_state=tmp_path / "chezmoistate.boltdb")
    managed = _run_chezmoi(cli.managed(override_data=override)).splitlines()
    assert MICROVM_TARGETS.intersection(managed) == (MICROVM_TARGETS if enabled else set())

    config_dir = tmp_path / ".config/openshell"
    config_dir.mkdir(mode=0o700, parents=True)
    gateway = config_dir / "gateways" / "test-gateway"
    gateway.parent.mkdir()
    gateway.write_text("OpenShell gateway state", encoding="utf-8")
    _run_chezmoi(cli.apply(config_dir, exclude="scripts", override_data=override))
    assert S_IMODE(config_dir.stat().st_mode) == 0o700
    assert gateway.read_text(encoding="utf-8") == "OpenShell gateway state"

    if enabled:
        config = tomllib.loads(
            _run_chezmoi(cli.cat(tmp_path / ".config/openshell/microvm-gateway.toml", override_data=override))
        )["openshell"]
        state_dir = tmp_path / ".local/state/openshell-microvm"
        assert config["gateway"]["bind_address"] == "127.0.0.1:17671"
        assert config["gateway"]["compute_driver"] == "vm"
        assert config["gateway"]["guest_tls_ca"] == str(state_dir / "tls/ca.crt")
        assert config["drivers"]["vm"]["state_dir"] == str(state_dir / "vm")
        assert config["gateway"]["driver_dir"] == str(tmp_path / ".local/bin")
        assert config["drivers"]["vm"]["default_image"] == (
            "nvcr.io/nvidia/base/ubuntu@sha256:494398fac1b07614c63ba179e3558d84a5a9ce19a6374560ceac04d822462e45"
        )
        assert config["drivers"]["vm"]["bootstrap_image"] == config["drivers"]["vm"]["default_image"]


def test_microvm_service_uses_quoted_destination_paths(tmp_path: Path) -> None:
    source = tmp_path / "source"
    shutil.copytree(CHEZMOI_SOURCE, source, ignore=shutil.ignore_patterns(".chezmoiexternals"))
    destination = tmp_path / "home with 100%"
    destination.mkdir()
    unit = _run_chezmoi(
        _chezmoi_cli(destination, source=source).cat(
            destination / ".config/systemd/user/openshell-microvm.service",
            override_data={
                "chezmoi": _platform("linux", "amd64", WSL_KERNEL),
                "local": {"bin": {"openshell": {"installation_method": "github_releases", "microvm": True}}},
            },
        )
    ).splitlines()
    home = tmp_path / "home with 100%%"
    gateway = f'":{home}/.local/bin/openshell-gateway"'
    tls_dir = home / ".local/state/openshell-microvm/tls"
    config = home / ".config/openshell/microvm-gateway.toml"
    assert f'Environment="OPENSHELL_LOCAL_TLS_DIR={tls_dir}"' in unit
    assert any(line.startswith(f'ExecStartPre={gateway} generate-certs --output-dir "{tls_dir}" ') for line in unit)
    assert f'ExecStart={gateway} --config "{config}" --health-port 0' in unit


def _image_source(tmp_path: Path, *, image_inputs: bool = True) -> Path:
    # Chezmoi reads external archives before filtering managed entries.
    source = tmp_path / "source"
    source.mkdir()
    for name in (".chezmoidata", ".chezmoitemplates"):
        shutil.copytree(CHEZMOI_SOURCE / name, source / name)
    for name in (".chezmoidata.toml", ".chezmoiignore.tmpl", OPENSHELL_IMAGE_SCRIPT.name):
        shutil.copy2(CHEZMOI_SOURCE / name, source / name)
    if image_inputs:
        for original in (OPENSHELL_DOCKERFILE, OPENSHELL_SANDBOX_CONFIG):
            target = source / original.relative_to(REPO_ROOT)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(original, target)
    return source


def _microvm_override(source: Path, *, auto_rebuild_image: bool | None = None) -> dict[str, object]:
    data: dict[str, object] = {
        "chezmoi": _platform("linux", "amd64", WSL_KERNEL) | {"workingTree": str(source)},
        "local": {"bin": {"openshell": {"installation_method": "github_releases", "microvm": True}}},
    }
    if auto_rebuild_image is not None:
        data["openshell"] = {"auto_rebuild_image": auto_rebuild_image}
    return data


def test_openshell_image_rebuild_ignored_by_default(tmp_path: Path, microvm_case: tuple[str, bool]) -> None:
    override, _ = microvm_case
    source = _image_source(tmp_path)
    cli = _chezmoi_cli(tmp_path, source=source, persistent_state=tmp_path / "chezmoistate.boltdb")
    managed = _run_chezmoi(cli.managed(include="scripts", exclude="externals", override_data=override)).splitlines()
    assert "openshell_image.sh" not in managed
    rendered = _run_chezmoi(cli.execute_template(file=source / OPENSHELL_IMAGE_SCRIPT.name, override_data=override))
    assert rendered == ""


@pytest.mark.parametrize(
    ("system", "arch", "osrelease", "openshell"),
    [
        pytest.param("linux", "amd64", WSL_KERNEL, {"installation_method": "github_releases", "microvm": False}),
        pytest.param("darwin", "arm64", "", {"installation_method": "github_releases", "microvm": True}),
    ],
)
def test_openshell_image_rebuild_ignored_when_microvm_disabled(
    tmp_path: Path,
    system: str,
    arch: str,
    osrelease: str,
    openshell: dict[str, object],
) -> None:
    override = {
        "chezmoi": _platform(system, arch, osrelease),
        "local": {"bin": {"openshell": openshell}},
        "openshell": {"auto_rebuild_image": True},
    }
    source = _image_source(tmp_path)
    cli = _chezmoi_cli(tmp_path, source=source, persistent_state=tmp_path / "chezmoistate.boltdb")
    managed = _run_chezmoi(
        cli.managed(include="scripts", exclude="externals", override_data=override),
        extra_env={"OPENSHELL_REBUILD_IMAGE": "1"},
    ).splitlines()
    assert "openshell_image.sh" not in managed
    rendered = _run_chezmoi(
        cli.execute_template(file=source / OPENSHELL_IMAGE_SCRIPT.name, override_data=override),
        extra_env={"OPENSHELL_REBUILD_IMAGE": "1"},
    )
    assert rendered == ""


def test_openshell_image_rebuild_skips_when_image_inputs_absent(tmp_path: Path) -> None:
    source = _image_source(tmp_path, image_inputs=False)
    cli = _chezmoi_cli(tmp_path, source=source, persistent_state=tmp_path / "chezmoistate.boltdb")
    rendered = _run_chezmoi(
        cli.execute_template(
            file=source / OPENSHELL_IMAGE_SCRIPT.name,
            override_data=_microvm_override(source, auto_rebuild_image=True),
        ),
        extra_env={"OPENSHELL_REBUILD_IMAGE": "1"},
    )
    assert rendered == ""


@pytest.mark.parametrize("trigger", ["config_flag", "env_var"])
def test_openshell_image_rebuild_renders_and_passes_shellcheck(tmp_path: Path, trigger: str) -> None:
    source = _image_source(tmp_path)
    override = _microvm_override(source, auto_rebuild_image=True if trigger == "config_flag" else None)
    extra_env = {"OPENSHELL_REBUILD_IMAGE": "1"} if trigger == "env_var" else None

    cli = _chezmoi_cli(tmp_path, source=source, persistent_state=tmp_path / "chezmoistate.boltdb")
    managed = _run_chezmoi(
        cli.managed(include="scripts", exclude="externals", override_data=override),
        extra_env=extra_env,
    ).splitlines()
    assert "openshell_image.sh" in managed

    rendered = _run_chezmoi(
        cli.execute_template(file=source / OPENSHELL_IMAGE_SCRIPT.name, override_data=override),
        extra_env=extra_env,
    )
    lines = rendered.splitlines()
    assert lines[:2] == ["#!/usr/bin/env bash", "set -euo pipefail"]

    dockerfile_sha = hashlib.sha256(OPENSHELL_DOCKERFILE.read_bytes()).hexdigest()
    sandbox_config_sha = hashlib.sha256(OPENSHELL_SANDBOX_CONFIG.read_bytes()).hexdigest()
    assert f"# Dockerfile hash: {dockerfile_sha}" in lines
    assert f"# sandbox-chezmoi.toml hash: {sandbox_config_sha}" in lines
    assert ".github/workflows/openshell-image.yml" in rendered
    assert "GHCR" in rendered

    script_path = tmp_path / "openshell_image.sh"
    script_path.write_text(rendered, encoding="utf-8")
    script_path.chmod(0o755)

    shellcheck = shutil.which("shellcheck")
    assert shellcheck is not None
    lint = subprocess.run([shellcheck, "-x", str(script_path)], capture_output=True, text=True, check=False)
    assert lint.returncode == 0, lint.stdout + lint.stderr

    short_sha = subprocess.check_output(
        ["git", "-C", str(REPO_ROOT), "rev-parse", "--short", "HEAD"],
        text=True,
    ).strip()

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    bash_bin = shutil.which("bash")
    git_bin = shutil.which("git")
    assert bash_bin is not None
    assert git_bin is not None
    (bin_dir / "bash").symlink_to(bash_bin)
    (bin_dir / "git").symlink_to(git_bin)

    # Missing docker fails clearly.
    missing_docker = subprocess.run(
        [str(script_path)],
        env={"PATH": str(bin_dir)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert missing_docker.returncode == 1
    assert "docker" in missing_docker.stderr

    log_file = tmp_path / "invocations.log"
    docker_stub = bin_dir / "docker"
    docker_stub.write_text(
        f'#!/usr/bin/env bash\nset -euo pipefail\nprintf "docker %s\\n" "$*" >> "{log_file}"\ncat >/dev/null\n',
        encoding="utf-8",
    )
    docker_stub.chmod(0o755)

    # Missing openshell fails clearly.
    missing_openshell = subprocess.run(
        [str(script_path)],
        env={"PATH": str(bin_dir)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert missing_openshell.returncode == 1
    assert "openshell" in missing_openshell.stderr

    openshell_stub = bin_dir / "openshell"
    openshell_stub.write_text(
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        f'printf "openshell %s\\n" "$*" >> "{log_file}"\n'
        'if [[ "${1:-}" == "sandbox" && "${2:-}" == "template" && "${3:-}" == "delete" ]]; then\n'
        '  if [[ "${TEST_DELETE_MODE:-}" == "not_found" ]]; then\n'
        '    echo "Error: template dotfiles-task not found" >&2\n'
        "    exit 1\n"
        '  elif [[ "${TEST_DELETE_MODE:-}" == "error" ]]; then\n'
        '    echo "Error: gateway unreachable" >&2\n'
        "    exit 1\n"
        "  fi\n"
        "fi\n",
        encoding="utf-8",
    )
    openshell_stub.chmod(0o755)

    run_env = {"PATH": f"{bin_dir}:{os.defpath}", "TEST_DELETE_MODE": "not_found"}
    success_res = subprocess.run([str(script_path)], env=run_env, capture_output=True, text=True, check=False)
    assert success_res.returncode == 0, success_res.stderr
    logged = log_file.read_text(encoding="utf-8").splitlines()
    assert (
        f"docker build --platform linux/amd64 -f src/openshell/images/shared/Dockerfile "
        f"-t dotfiles-openshell-sandbox:{short_sha} -t dotfiles-openshell-sandbox:local -"
    ) in logged
    assert (
        f"openshell sandbox template create -g openshell-microvm dotfiles-task "
        f"--image dotfiles-openshell-sandbox:{short_sha} --cpu 4 --memory 4Gi "
        f"--env MISE_JOBS=2 --env CODEX_HOME=/sandbox/.codex-dispatch"
    ) in logged

    # Unexpected delete errors fail fast without creating the template.
    log_file.unlink()
    error_res = subprocess.run(
        [str(script_path)],
        env={"PATH": f"{bin_dir}:{os.defpath}", "TEST_DELETE_MODE": "error"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert error_res.returncode == 1
    assert "gateway unreachable" in error_res.stderr
    assert not any("sandbox template create" in line for line in log_file.read_text(encoding="utf-8").splitlines())
