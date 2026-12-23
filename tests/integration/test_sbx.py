import json
import os
import pty
import re
import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest

from chezmoi_cli import ChezmoiCli

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
CHEZMOI_SOURCE = REPO_ROOT / "src" / "chezmoi"
SBX_CATALOG = CHEZMOI_SOURCE / ".chezmoidata" / "bin" / "sbx.toml"
SBX_SETTINGS_CATALOG = CHEZMOI_SOURCE / ".chezmoidata" / "sbx" / "settings.toml"
SBX_RESTART_SCRIPT = CHEZMOI_SOURCE / ".chezmoiscripts" / "005_sbx" / "run_after_01_restart-daemon.py.tmpl"
SBX_SETTINGS_SCRIPT = CHEZMOI_SOURCE / ".chezmoiscripts" / "005_sbx" / "run_after_02_setup-settings.sh.tmpl"
SBX_OAUTH_SCRIPT = CHEZMOI_SOURCE / ".chezmoiscripts" / "005_sbx" / "run_once_after_03_setup-oauth.sh.tmpl"
SBX_KVM_SCRIPT = CHEZMOI_SOURCE / ".chezmoiscripts" / "run_after_04_configure-kvm-group.sh.tmpl"
LEGACY_TARGETS = (
    ".local/bin/sbx-agy",
    ".local/bin/tools/sbx-agy",
    ".local/share/sbx/AGENTS.md",
    ".local/share/sbx/mixins/chezmoi-init/spec.yaml",
    ".local/share/sbx/mixins/git-config/files/home/.gitconfig",
    ".local/share/sbx/mixins/git-config/spec.yaml",
    ".local/share/sbx/mixins/mise/files/home/.config/mise/config.toml",
    ".local/share/sbx/mixins/mise/spec.yaml",
    ".local/share/sbx/sandboxes/agy/spec.yaml",
)


def test_sbx_release_catalog_defines_checksums():
    """Require a version and sha256 checksums for all supported platforms."""
    with SBX_CATALOG.open("rb") as catalog_file:
        catalog = tomllib.load(catalog_file)

    sbx = catalog["bin"]["sbx"]
    assert isinstance(sbx["version"], str) and sbx["version"]
    checksums = sbx["github_releases"]["checksums"]
    assert set(checksums) == {"darwin_arm64", "linux_amd64", "linux_arm64"}
    for digest in checksums.values():
        assert re.fullmatch(r"[0-9a-f]{64}", digest), digest


def test_sbx_does_not_manage_legacy_host_integration_targets():
    """Keep SBX limited to its binary rather than host-managed launchers or kits."""
    result = (
        ChezmoiCli(source=CHEZMOI_SOURCE)
        .managed(include="files", exclude="externals", format="json", path_style="all")
        .run(check=True)
    )
    managed_targets = json.loads(result.stdout)

    for target in LEGACY_TARGETS:
        assert target not in managed_targets


def _render_sbx_script(
    script_path: Path, override_data: dict[str, object], destination: Path | None = None
) -> subprocess.CompletedProcess[str]:
    return (
        ChezmoiCli(config="/dev/null", config_format="toml", source=REPO_ROOT, destination=destination)
        .execute_template(file=script_path, override_data=override_data)
        .run()
    )


def _render_sbx_settings_script(
    override_data: dict[str, object], destination: Path | None = None
) -> subprocess.CompletedProcess[str]:
    return _render_sbx_script(SBX_SETTINGS_SCRIPT, override_data, destination=destination)


def _run_rendered_sbx_restart_script(
    tmp_path: Path,
    version_json: str,
    restart_on_update: bool | None = None,
):
    sbx_data: dict[str, object] = {}
    if restart_on_update is not None:
        sbx_data["daemon"] = {"restart_on_update": restart_on_update}
    rendered = _render_sbx_script(
        SBX_RESTART_SCRIPT,
        {
            "local": {"bin": {"sbx": {"installation_method": "github_releases"}}},
            "sbx": sbx_data,
        },
        destination=tmp_path,
    )
    assert rendered.returncode == 0, rendered.stderr

    calls = tmp_path / "calls"
    fake_sbx = tmp_path / "sbx"
    fake_sbx.write_text(
        "#!/bin/sh\n"
        'printf \'%s\\n\' "$*" >> "$SBX_TEST_CALLS"\n'
        "if [ \"$1 $2\" = 'version --json' ]; then\n"
        '  if [ -n "$SBX_TEST_VERSION_JSON" ]; then\n'
        "    printf '%s\\n' \"$SBX_TEST_VERSION_JSON\"\n"
        "  fi\n"
        "  exit 0\n"
        "fi\n"
        "if [ \"$1 $2\" = 'daemon restart' ]; then\n"
        "  exit 0\n"
        "fi\n",
        encoding="utf-8",
    )
    fake_sbx.chmod(0o755)

    env = os.environ.copy()
    env.update(
        {
            "PATH": f"{tmp_path}:{env['PATH']}",
            "SBX_TEST_CALLS": str(calls),
            "SBX_TEST_VERSION_JSON": version_json,
        }
    )
    result = subprocess.run(
        ["python3", "-"],
        input=rendered.stdout,
        capture_output=True,
        check=False,
        env=env,
        text=True,
    )
    recorded_calls = calls.read_text(encoding="utf-8").splitlines() if calls.exists() else []
    return result, recorded_calls


def _run_rendered_sbx_settings_script(tmp_path: Path, current: str, get_rc: int = 0, set_rc: int = 0):
    rendered = _render_sbx_settings_script(
        {
            "local": {"bin": {"sbx": {"installation_method": "github_releases"}}},
            "sbx": {
                "settings": {
                    "kit_allowed_sources": {
                        "docker_hub": "docker.io/",
                        "github_docker": "github.com/docker/",
                    },
                }
            },
        },
        destination=tmp_path,
    )
    assert rendered.returncode == 0, rendered.stderr

    calls = tmp_path / "calls"
    fake_sbx = tmp_path / "sbx"
    fake_sbx.write_text(
        "#!/bin/sh\n"
        'printf \'%s\\n\' "$*" >> "$SBX_TEST_CALLS"\n'
        "if [ \"$1 $2\" = 'settings get' ]; then\n"
        "  printf '%s\\n' \"$SBX_TEST_CURRENT\"\n"
        '  exit "$SBX_TEST_GET_RC"\n'
        "fi\n"
        "if [ \"$1 $2\" = 'settings set' ]; then\n"
        '  exit "$SBX_TEST_SET_RC"\n'
        "fi\n",
        encoding="utf-8",
    )
    fake_sbx.chmod(0o755)

    env = os.environ.copy()
    env.update(
        {
            "PATH": f"{tmp_path}:{env['PATH']}",
            "SBX_TEST_CALLS": str(calls),
            "SBX_TEST_CURRENT": current,
            "SBX_TEST_GET_RC": str(get_rc),
            "SBX_TEST_SET_RC": str(set_rc),
        }
    )
    result = subprocess.run(
        ["bash"],
        input=rendered.stdout,
        capture_output=True,
        check=False,
        env=env,
        text=True,
    )
    recorded_calls = calls.read_text(encoding="utf-8").splitlines() if calls.exists() else []
    return result, recorded_calls


def test_sbx_settings_catalog_declares_complete_approved_kit_source_list():
    with SBX_SETTINGS_CATALOG.open("rb") as catalog_file:
        catalog = tomllib.load(catalog_file)

    assert catalog["sbx"]["settings"]["kit_allowed_sources"] == {
        "docker_hub": "docker.io/",
        "github_docker": "github.com/docker/",
    }


def test_sbx_settings_script_renders_only_when_enabled():
    disabled = _render_sbx_settings_script(
        {
            "local": {"bin": {"sbx": {"installation_method": "none"}}},
            "sbx": {
                "settings": {
                    "kit_allowed_sources": {"docker_hub": "docker.io/"},
                }
            },
        }
    )

    assert disabled.returncode == 0, disabled.stderr
    assert disabled.stdout == ""


def test_sbx_settings_script_uses_existing_sbx_installation_opt_in():
    rendered = _render_sbx_settings_script(
        {
            "local": {"bin": {"sbx": {"installation_method": "github_releases"}}},
            "sbx": {
                "settings": {
                    "kit_allowed_sources": {
                        "docker_hub": "docker.io/",
                        "github_docker": "github.com/docker/",
                    },
                }
            },
        }
    )

    assert rendered.returncode == 0, rendered.stderr
    assert "settings get kit.allowedSources" in rendered.stdout


def test_sbx_settings_script_preserves_every_declared_source_when_updating(tmp_path):
    result, calls = _run_rendered_sbx_settings_script(tmp_path, '["docker.io/"]')

    assert result.returncode == 0, result.stderr
    assert calls == [
        "settings get kit.allowedSources",
        'settings set kit.allowedSources ["docker.io/","github.com/docker/"]',
    ]


def test_sbx_settings_script_is_idempotent_for_matching_sources(tmp_path):
    result, calls = _run_rendered_sbx_settings_script(
        tmp_path,
        '["docker.io/", "github.com/docker/"]',
    )

    assert result.returncode == 0, result.stderr
    assert calls == ["settings get kit.allowedSources"]


def test_sbx_settings_script_skips_update_when_daemon_is_unavailable(tmp_path):
    result, calls = _run_rendered_sbx_settings_script(tmp_path, "", get_rc=1)

    assert result.returncode == 0, result.stderr
    assert calls == ["settings get kit.allowedSources"]
    assert "Skipping SBX settings configuration" in result.stdout


def test_sbx_settings_script_skips_when_daemon_fails_during_update(tmp_path):
    result, calls = _run_rendered_sbx_settings_script(tmp_path, '["docker.io/"]', set_rc=1)

    assert result.returncode == 0, result.stderr
    assert calls == [
        "settings get kit.allowedSources",
        'settings set kit.allowedSources ["docker.io/","github.com/docker/"]',
    ]
    assert "Unable to configure kit.allowedSources" in result.stdout


def test_sbx_restart_script_renders_only_when_enabled():
    disabled = _render_sbx_script(
        SBX_RESTART_SCRIPT,
        {"local": {"bin": {"sbx": {"installation_method": "none"}}}},
    )

    assert disabled.returncode == 0, disabled.stderr
    assert disabled.stdout == ""


def test_sbx_restart_script_restarts_daemon_on_version_mismatch_by_default(tmp_path):
    mismatch_json = json.dumps(
        {
            "client": {"version": "v0.54.0", "revision": "newrev"},
            "server": {"state": "running", "version": "v0.53.0", "revision": "oldrev"},
        }
    )
    result, calls = _run_rendered_sbx_restart_script(tmp_path, mismatch_json)

    assert result.returncode == 0, result.stderr
    assert calls == ["version --json", "daemon restart"]


def test_sbx_restart_script_skips_daemon_restart_when_disabled(tmp_path):
    mismatch_json = json.dumps(
        {
            "client": {"version": "v0.54.0", "revision": "newrev"},
            "server": {"state": "running", "version": "v0.53.0", "revision": "oldrev"},
        }
    )
    result, calls = _run_rendered_sbx_restart_script(
        tmp_path,
        mismatch_json,
        restart_on_update=False,
    )

    assert result.returncode == 0, result.stderr
    assert calls == ["version --json"]
    assert "sbx.daemon.restart_on_update=false" in result.stderr


def test_sbx_restart_script_is_noop_when_versions_match(tmp_path):
    matching_json = json.dumps(
        {
            "client": {"version": "v0.54.0", "revision": "samerev"},
            "server": {"state": "running", "version": "v0.54.0", "revision": "samerev"},
        }
    )
    result, calls = _run_rendered_sbx_restart_script(tmp_path, matching_json)

    assert result.returncode == 0, result.stderr
    assert calls == ["version --json"]


def test_sbx_settings_script_skips_when_sbx_is_unavailable(tmp_path):
    rendered = _render_sbx_settings_script(
        {
            "local": {"bin": {"sbx": {"installation_method": "github_releases"}}},
            "sbx": {
                "settings": {
                    "kit_allowed_sources": {"docker_hub": "docker.io/"},
                }
            },
        },
        destination=tmp_path,
    )
    assert rendered.returncode == 0, rendered.stderr

    env = os.environ.copy()
    env["PATH"] = str(tmp_path)
    result = subprocess.run(
        ["/bin/bash"],
        input=rendered.stdout,
        capture_output=True,
        check=False,
        env=env,
        text=True,
    )

    assert result.returncode == 0, result.stderr
    assert "sbx is unavailable" in result.stdout


def _render_sbx_kvm_script(override_data: dict) -> subprocess.CompletedProcess[str]:
    data = {
        "chezmoi": {"os": "linux", "username": "mkobit"},
        "local": {"bin": {"sbx": {"installation_method": "github_releases"}}},
    }
    for key, val in override_data.items():
        if isinstance(val, dict) and key in data and isinstance(data[key], dict):
            data[key] = {**data[key], **val}
        else:
            data[key] = val

    return (
        ChezmoiCli(config="/dev/null", config_format="toml", source=REPO_ROOT)
        .execute_template(file=SBX_KVM_SCRIPT, override_data=data)
        .run()
    )


def test_sbx_kvm_script_renders_only_when_enabled_on_linux():
    enabled = _render_sbx_kvm_script({})
    assert enabled.returncode == 0, enabled.stderr
    assert "target_user=" in enabled.stdout
    assert "usermod -aG kvm" in enabled.stdout

    disabled = _render_sbx_kvm_script({"local": {"bin": {"sbx": {"installation_method": "none"}}}})
    assert disabled.returncode == 0, disabled.stderr
    assert disabled.stdout == ""

    darwin = _render_sbx_kvm_script({"chezmoi": {"os": "darwin"}})
    assert darwin.returncode == 0, darwin.stderr
    assert darwin.stdout == ""


def test_sbx_kvm_script_is_noop_when_user_already_in_kvm_group(tmp_path):
    rendered = _render_sbx_kvm_script({})
    assert rendered.returncode == 0, rendered.stderr

    # Create mock `id` that includes `kvm`
    fake_id = tmp_path / "id"
    fake_id.write_text("#!/bin/sh\necho 'mkobit adm kvm'\n", encoding="utf-8")
    fake_id.chmod(0o755)

    # Create fake `sudo` that records calls
    calls = tmp_path / "calls"
    fake_sudo = tmp_path / "sudo"
    fake_sudo.write_text(f'#!/bin/sh\necho "$*" >> {calls}\n', encoding="utf-8")
    fake_sudo.chmod(0o755)

    env = os.environ.copy()
    env["PATH"] = f"{tmp_path}:{env['PATH']}"
    result = subprocess.run(
        ["/bin/bash"],
        input=rendered.stdout,
        capture_output=True,
        check=False,
        env=env,
        text=True,
    )

    assert result.returncode == 0, result.stderr
    assert not calls.exists()


def test_sbx_kvm_script_skips_when_no_sudo_access(tmp_path):
    rendered = _render_sbx_kvm_script({})
    assert rendered.returncode == 0, rendered.stderr

    # Create mock `id` that does NOT include `kvm`
    fake_id = tmp_path / "id"
    fake_id.write_text("#!/bin/sh\necho 'mkobit adm'\n", encoding="utf-8")
    fake_id.chmod(0o755)

    # Create fake `sudo` that fails for `-n true`
    fake_sudo = tmp_path / "sudo"
    fake_sudo.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    fake_sudo.chmod(0o755)

    env = os.environ.copy()
    env["PATH"] = f"{tmp_path}:{env['PATH']}"
    result = subprocess.run(
        ["/bin/bash"],
        input=rendered.stdout,
        capture_output=True,
        check=False,
        env=env,
        text=True,
    )

    assert result.returncode == 0, result.stderr
    assert "skipping kvm group" in result.stdout


def test_sbx_kvm_script_adds_user_to_kvm_when_missing(tmp_path):
    rendered = _render_sbx_kvm_script({})
    assert rendered.returncode == 0, rendered.stderr

    # Create mock `id` that does NOT include `kvm`
    fake_id = tmp_path / "id"
    fake_id.write_text("#!/bin/sh\necho 'mkobit adm'\n", encoding="utf-8")
    fake_id.chmod(0o755)

    # Create fake `sudo` that succeeds and records calls
    calls = tmp_path / "calls"
    fake_sudo = tmp_path / "sudo"
    fake_sudo.write_text(
        f'#!/bin/sh\nif [ "$1" = \'-n\' ]; then exit 0; fi\necho "$*" >> {calls}\n',
        encoding="utf-8",
    )
    fake_sudo.chmod(0o755)

    # Create fake `getent`
    fake_getent = tmp_path / "getent"
    fake_getent.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    fake_getent.chmod(0o755)

    # Create fake `stat` reporting kvm:660
    fake_stat = tmp_path / "stat"
    fake_stat.write_text(
        "#!/bin/sh\nif [ \"$2\" = '%G' ]; then echo 'kvm'; elif [ \"$2\" = '%a' ]; then echo '660'; fi\n",
        encoding="utf-8",
    )
    fake_stat.chmod(0o755)

    env = os.environ.copy()
    env["PATH"] = f"{tmp_path}:{env['PATH']}"
    result = subprocess.run(
        ["/bin/bash"],
        input=rendered.stdout,
        capture_output=True,
        check=False,
        env=env,
        text=True,
    )

    assert result.returncode == 0, result.stderr
    recorded_calls = calls.read_text(encoding="utf-8").splitlines() if calls.exists() else []
    assert any("usermod -aG kvm" in call for call in recorded_calls)


@pytest.mark.parametrize("provider", ["sbx", "none"])
@pytest.mark.parametrize(
    ("system", "arch", "macos_version", "expected"),
    [
        ("linux", "amd64", "", "github_releases"),
        ("linux", "arm64", "", "github_releases"),
        ("linux", "386", "", "none"),
        ("darwin", "arm64", "13.6.9", "none"),
        ("darwin", "arm64", "14.0", "github_releases"),
        ("darwin", "arm64", "15.7.1", "github_releases"),
        ("darwin", "amd64", "15.7.1", "none"),
        ("windows", "amd64", "", "none"),
        ("freebsd", "amd64", "", "none"),
    ],
)
def test_sbx_init_selects_supported_installation(tmp_path, system, arch, macos_version, expected, provider):
    """Select the installation independently of the agent sandbox provider."""
    sw_vers = tmp_path / "sw_vers"
    calls = tmp_path / "sw-vers-calls"
    sw_vers.write_text(
        f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{calls}"\nprintf "%s\\n" "{macos_version}"\n',
        encoding="utf-8",
    )
    sw_vers.chmod(0o755)
    chezmoi = shutil.which("chezmoi")
    assert chezmoi is not None
    config = tmp_path / "config.toml"
    platform = {"chezmoi": {"os": system, "arch": arch}, "ai": {"sandbox": {"provider": provider}}}
    initialized = (
        ChezmoiCli(
            executable=chezmoi,
            config="/dev/null",
            config_format="toml",
            source=REPO_ROOT,
            destination=tmp_path,
        )
        .execute_template(file=CHEZMOI_SOURCE / ".chezmoi.toml.tmpl", init=True, override_data=platform)
        .run(env={**os.environ, "CI": "1", "PATH": f"{tmp_path}:{os.defpath}"}, check=True)
    )
    config.write_text(initialized.stdout, encoding="utf-8")
    data = tomllib.loads(initialized.stdout)["data"]
    assert data["local"]["bin"]["sbx"]["installation_method"] == expected
    if system == "darwin" and arch == "arm64":
        assert calls.read_text().splitlines() == ["-productVersion"]
    else:
        assert not calls.exists()

    def render(relative):
        result = (
            ChezmoiCli(
                executable=chezmoi,
                config=config,
                source=REPO_ROOT,
                destination=tmp_path,
            )
            .execute_template(file=CHEZMOI_SOURCE / relative, override_data=platform)
            .run(check=True)
        )
        return result.stdout

    brewfile = render("dot_Brewfile.tmpl")
    assert "docker/tap/sbx" not in brewfile
    external = tomllib.loads(render("dot_local/.chezmoiexternals/sbx.toml.tmpl"))
    symlink = render("dot_local/bin/symlink_sbx.tmpl")
    if expected == "github_releases":
        with SBX_CATALOG.open("rb") as catalog_file:
            sbx_version = tomllib.load(catalog_file)["bin"]["sbx"]["version"]
        archive, binary, stripped = (
            ("darwin", "Sbx.app/Contents/MacOS/sbx", 0) if system == "darwin" else (f"linux-{arch}", "sbx", 1)
        )
        assert external["lib/docker-sbx"]["url"].endswith(f"/v{sbx_version}/DockerSandboxes-{archive}.tar.gz")
        assert external["lib/docker-sbx"]["stripComponents"] == stripped
        assert symlink == f"{tmp_path}/.local/lib/docker-sbx/{binary}"
    else:
        assert external == {}
        assert symlink == ""


@pytest.mark.integration
@pytest.mark.chezmoi_installation("local.bin.sbx", methods={"github_releases"})
def test_sbx_installed_cli_version(host, chezmoi_data):
    """Fail when an enabled SBX installation is absent or cannot report its version."""
    present = host.run("command -v sbx")
    assert present.rc == 0, f"SBX is enabled but absent: {present.stderr}"
    result = host.run("sbx --version")
    assert result.rc == 0, f"sbx --version failed: {result.stderr}"
    version = re.search(r"\bsbx version v?(\d+\.\d+\.\d+)\b", result.stdout)
    assert version is not None, result.stdout
    assert version[1] == chezmoi_data["bin"]["sbx"]["version"]


@pytest.mark.integration
@pytest.mark.chezmoi_installation("local.bin.sbx", methods={"github_releases"})
def test_sbx_installed_kit_allowed_sources(host, chezmoi_data):
    """Check that SBX uses the kit sources declared in chezmoi data."""
    expected_sources = chezmoi_data["sbx"]["settings"]["kit_allowed_sources"]
    result = host.run("sbx settings get kit.allowedSources")
    assert result.rc == 0, f"Unable to read SBX kit.allowedSources: {result.stderr}"
    assert json.loads(result.stdout) == [expected_sources[key] for key in sorted(expected_sources)]


def _render_sbx_oauth_script(
    override_data: dict[str, object], destination: Path | None = None
) -> subprocess.CompletedProcess[str]:
    return (
        ChezmoiCli(config="/dev/null", config_format="toml", source=CHEZMOI_SOURCE, destination=destination)
        .execute_template(file=SBX_OAUTH_SCRIPT, override_data=override_data)
        .run()
    )


def test_sbx_oauth_init_defaults(tmp_path):
    """Default SBX OAuth to false in CI and true in personal non-CI init."""
    chezmoi = shutil.which("chezmoi")
    assert chezmoi is not None

    def init_with_env(env_updates: dict[str, str | None]) -> bool:
        env = os.environ.copy()
        for key, value in env_updates.items():
            if value is None:
                env.pop(key, None)
            else:
                env[key] = value
        initialized = (
            ChezmoiCli(
                executable=chezmoi,
                config="/dev/null",
                config_format="toml",
                source=REPO_ROOT,
                destination=tmp_path,
            )
            .execute_template(
                file=CHEZMOI_SOURCE / ".chezmoi.toml.tmpl",
                init=True,
                override_data={"chezmoi": {"os": "linux", "arch": "amd64"}},
            )
            .run(env=env, check=True)
        )
        return tomllib.loads(initialized.stdout)["data"]["sbx"]["oauth"]["configure"]

    assert init_with_env({"CI": "1"}) is False
    assert init_with_env({"CI": None}) is True


@pytest.mark.parametrize(
    ("method", "configure"),
    [
        ("none", False),
        ("none", True),
        ("github_releases", False),
        ("github_releases", None),
    ],
)
def test_sbx_oauth_script_renders_only_when_opted_in(method, configure):
    override: dict[str, object] = {"local": {"bin": {"sbx": {"installation_method": method}}}}
    if configure is not None:
        override["sbx"] = {"oauth": {"configure": configure}}
    rendered = _render_sbx_oauth_script(override)
    assert rendered.returncode == 0, rendered.stderr
    assert rendered.stdout == ""


def test_sbx_oauth_script_passes_shellcheck(tmp_path):
    shellcheck = shutil.which("shellcheck")
    if shellcheck is None:
        pytest.skip("shellcheck is not installed")
    tmp_path.mkdir(parents=True, exist_ok=True)
    rendered = _render_sbx_oauth_script(
        {
            "local": {"bin": {"sbx": {"installation_method": "github_releases"}}},
            "sbx": {"oauth": {"configure": True}},
        },
        destination=tmp_path,
    )
    assert rendered.returncode == 0, rendered.stderr
    script = tmp_path / "setup-oauth.sh"
    script.write_text(rendered.stdout, encoding="utf-8")
    result = subprocess.run([shellcheck, "-x", str(script)], capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stdout + result.stderr


def _run_sbx_oauth_script(
    tmp_path: Path, secrets_payload: dict, *, use_pty: bool = True, ci: str = "", include_sbx: bool = True
):
    tmp_path.mkdir(parents=True, exist_ok=True)
    rendered = _render_sbx_oauth_script(
        {
            "local": {"bin": {"sbx": {"installation_method": "github_releases"}}},
            "sbx": {"oauth": {"configure": True}},
        },
        destination=tmp_path,
    )
    assert rendered.returncode == 0, rendered.stderr
    script = tmp_path / "setup-oauth.sh"
    script.write_text(rendered.stdout, encoding="utf-8")
    script.chmod(0o755)

    calls = tmp_path / "calls"
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    if include_sbx:
        fake_sbx = fake_bin / "sbx"
        fake_sbx.write_text(
            "#!/bin/sh\n"
            'printf \'%s\\n\' "$*" >> "$SBX_TEST_CALLS"\n'
            'if [ "$1 $2" = "secret ls" ]; then\n'
            "  printf '%s\\n' \"$SBX_TEST_SECRETS_JSON\"\n"
            "  exit 0\n"
            "fi\n"
            'if [ "$1 $2" = "secret set" ]; then\n'
            "  exit 0\n"
            "fi\n"
            "exit 1\n",
            encoding="utf-8",
        )
        fake_sbx.chmod(0o755)

    # Keep python3 available even when excluding sbx from PATH.
    base_path = os.path.dirname(shutil.which("python3") or "/usr/bin/python3")
    path_value = f"{fake_bin}:{base_path}" if include_sbx else base_path
    env = {
        "HOME": str(tmp_path),
        "PATH": path_value,
        "SBX_TEST_CALLS": str(calls),
        "SBX_TEST_SECRETS_JSON": json.dumps(secrets_payload),
    }
    if ci:
        env["CI"] = ci

    if use_pty:
        master_fd, slave_fd = pty.openpty()
        try:
            proc = subprocess.Popen(
                ["/bin/bash", str(script)],
                stdin=slave_fd,
                stdout=slave_fd,
                stderr=slave_fd,
                env=env,
                close_fds=True,
            )
            os.close(slave_fd)
            slave_fd = -1
            output = bytearray()
            while True:
                try:
                    chunk = os.read(master_fd, 4096)
                except OSError:
                    break
                if not chunk:
                    break
                output.extend(chunk)
            rc = proc.wait(timeout=10)
        finally:
            if slave_fd != -1:
                os.close(slave_fd)
            os.close(master_fd)
        stdout = output.decode("utf-8", errors="replace")
    else:
        completed = subprocess.run(
            ["/bin/bash", str(script)],
            capture_output=True,
            text=True,
            env=env,
            check=False,
            timeout=10,
        )
        rc = completed.returncode
        stdout = completed.stdout + completed.stderr

    recorded_calls = calls.read_text(encoding="utf-8").splitlines() if calls.exists() else []
    return rc, stdout, recorded_calls


@pytest.mark.parametrize(
    ("secrets_payload", "expected_calls"),
    [
        (
            {"secrets": []},
            [
                "secret ls --format json",
                "secret set openai --oauth",
                "secret set anthropic --oauth",
            ],
        ),
        (
            {
                "secrets": [
                    {"scope": "global", "type": "service", "name": "openai", "secret": "(oauth configured)"},
                ]
            },
            [
                "secret ls --format json",
                "secret set anthropic --oauth",
            ],
        ),
        (
            {
                "secrets": [
                    {"scope": "global", "type": "service", "name": "openai", "secret": "(oauth configured)"},
                    {"scope": "global", "type": "service", "name": "anthropic", "secret": "(oauth configured)"},
                ]
            },
            [
                "secret ls --format json",
            ],
        ),
    ],
    ids=["both-missing", "only-anthropic-missing", "both-configured"],
)
def test_sbx_oauth_script_configures_only_missing_global_oauth_secrets(tmp_path, secrets_payload, expected_calls):
    rc, output, calls = _run_sbx_oauth_script(tmp_path, secrets_payload, use_pty=True)
    assert rc == 0, output
    assert calls == expected_calls


def test_sbx_oauth_script_skips_in_ci_and_non_interactive_sessions(tmp_path):
    rc_ci, out_ci, calls_ci = _run_sbx_oauth_script(tmp_path / "ci", {"secrets": []}, use_pty=True, ci="1")
    assert rc_ci == 0, out_ci
    assert "CI session detected" in out_ci
    assert calls_ci == []

    rc_tty, out_tty, calls_tty = _run_sbx_oauth_script(tmp_path / "non-tty", {"secrets": []}, use_pty=False)
    assert rc_tty == 0, out_tty
    assert "Non-interactive session detected" in out_tty
    assert calls_tty == []


def test_sbx_oauth_script_skips_when_sbx_is_unavailable(tmp_path):
    rc, output, calls = _run_sbx_oauth_script(tmp_path, {"secrets": []}, use_pty=True, include_sbx=False)
    assert rc == 0, output
    assert "sbx is unavailable" in output
    assert calls == []
