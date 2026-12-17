import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest
import yaml
from chezmoi_test_data import installation_method

from chezmoi_cli import ChezmoiCli

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
CHEZMOI_SOURCE = REPO_ROOT / "src" / "chezmoi"
OPENSHELL_CATALOG = CHEZMOI_SOURCE / ".chezmoidata" / "bin" / "openshell.toml"
BIN_UPDATES_CATALOG = CHEZMOI_SOURCE / ".chezmoidata" / "bin-updates.toml"
OPENSHELL_DOCTOR_TEMPLATE = CHEZMOI_SOURCE / "dot_local" / "bin" / "executable_openshell-doctor.tmpl"
BINS_EXTERNAL_TEMPLATE = CHEZMOI_SOURCE / "dot_local" / "bin" / ".chezmoiexternals" / "bins.toml.tmpl"
BASH_CONFIG_TEMPLATE = CHEZMOI_SOURCE / "dot_dotfiles" / "bash" / "config.bash.tmpl"
ZSH_CONFIG_TEMPLATE = CHEZMOI_SOURCE / "dot_dotfiles" / "zsh" / "config.zsh.tmpl"
SANDBOX_GITCONFIG_TEMPLATE = CHEZMOI_SOURCE / "dot_config" / "ai-policy" / "git" / "sandbox.gitconfig.tmpl"
OPENSHELL_ROOT = REPO_ROOT / "src" / "openshell"
SANDBOX_CHEZMOI_CONFIG = OPENSHELL_ROOT / "images" / "shared" / "sandbox-chezmoi.toml"
SANDBOX_DOCKERFILE = OPENSHELL_ROOT / "images" / "shared" / "Dockerfile"
GITHUB_READ_ONLY_POLICY = OPENSHELL_ROOT / "policies" / "dotfiles" / "github-read-only.yaml"
GITHUB_PUSH_POLICY = OPENSHELL_ROOT / "policies" / "dotfiles" / "github-push.yaml"
AGY_POLICY = OPENSHELL_ROOT / "policies" / "agents" / "agy.yaml"
AGY_PROVIDER_PROFILE = OPENSHELL_ROOT / "provider-profiles" / "agy-dispatch.json"
CODEX_PROVIDER_PROFILE = OPENSHELL_ROOT / "provider-profiles" / "codex-dispatch.json"
CHEZMOI_SKILLS_POLICY = OPENSHELL_ROOT / "policies" / "chezmoi-skills" / "task.yaml"
CHEZMOI_SKILLS_PILOT = OPENSHELL_ROOT / "pilots" / "chezmoi-skills" / "run.py"
CHEZMOI_SKILLS_SETUP = OPENSHELL_ROOT / "pilots" / "chezmoi-skills" / "setup.sh"
AGY_AUTH_INIT_SCRIPT = CHEZMOI_SOURCE / "dot_local" / "bin" / "executable_agy-openshell-auth-init"
OPENSHELL_SKILL_DIR = (
    CHEZMOI_SOURCE
    / "dot_local"
    / "share"
    / "agent-plugins"
    / "marketplace"
    / "exact_plugins"
    / "exact_agent-workflows"
    / "exact_skills"
    / "exact_openshell-sandboxes"
)
OPENSHELL_BOOTSTRAP_DOC = REPO_ROOT / "docs" / "openshell-bootstrap.md"


def test_openshell_release_catalog_shape_and_checksums() -> None:
    """Keep the OpenShell release archive catalog well-formed with SHA256 checksums."""
    with OPENSHELL_CATALOG.open("rb") as catalog_file:
        catalog = tomllib.load(catalog_file)

    openshell = catalog["bin"]["openshell"]
    assert isinstance(openshell["version"], str)
    assert openshell["version"]
    gr = openshell["github_releases"]
    assert gr["repo"] == "NVIDIA/OpenShell"
    assert gr["external_type"] == "archive-file"
    assert gr["executable"] is True
    assert gr["checksum_type"] == "sha256"
    assert gr["tag_format"] == "v{version}"
    assert gr["filename_format"] == "openshell-{target}.tar.gz"
    assert gr["path_format"] == "openshell"
    assert gr["url_format"] == "{base}/{repo}/releases/download/{tag}/{filename}"
    assert gr["platforms"] == {
        "darwin_arm64": "aarch64-apple-darwin",
        "linux_amd64": "x86_64-unknown-linux-musl",
        "linux_arm64": "aarch64-unknown-linux-musl",
    }
    assert set(gr["checksums"]) == set(gr["platforms"])
    for checksum in gr["checksums"].values():
        assert isinstance(checksum, str)
        assert re.fullmatch(r"[0-9a-f]{64}", checksum)


def test_openshell_bin_updates_policy_declares_10d_cooldown() -> None:
    with BIN_UPDATES_CATALOG.open("rb") as updates_file:
        updates = tomllib.load(updates_file)

    tools = updates["bin_updates"]["tools"]
    assert tools["openshell"] == "10d"
    assert list(tools.keys()) == sorted(tools.keys())


@pytest.mark.parametrize(
    ("system", "arch", "expected_method", "expected_target"),
    [
        ("linux", "amd64", "github_releases", "x86_64-unknown-linux-musl"),
        ("linux", "arm64", "github_releases", "aarch64-unknown-linux-musl"),
        ("linux", "386", "none", ""),
        ("darwin", "arm64", "github_releases", "aarch64-apple-darwin"),
        ("darwin", "amd64", "none", ""),
        ("windows", "amd64", "none", ""),
        ("freebsd", "amd64", "none", ""),
    ],
)
def test_openshell_init_selects_supported_installation(
    tmp_path: Path,
    system: str,
    arch: str,
    expected_method: str,
    expected_target: str,
) -> None:
    sw_vers = tmp_path / "sw_vers"
    sw_vers.write_text('#!/bin/sh\nprintf "15.7.1\\n"\n', encoding="utf-8")
    sw_vers.chmod(0o755)
    chezmoi = shutil.which("chezmoi")
    assert chezmoi is not None
    config = tmp_path / "config.toml"
    platform = {"chezmoi": {"os": system, "arch": arch}}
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
    assert data["local"]["bin"]["openshell"]["installation_method"] == expected_method

    def render(template_path: Path, extra_override: dict | None = None) -> str:
        override = {**platform, **(extra_override or {})}
        result = (
            ChezmoiCli(executable=chezmoi, config=config, source=REPO_ROOT, destination=tmp_path)
            .execute_template(file=template_path, override_data=override)
            .run(check=True)
        )
        return result.stdout

    if expected_method == "github_releases":
        with OPENSHELL_CATALOG.open("rb") as catalog_file:
            catalog = tomllib.load(catalog_file)
        version = catalog["bin"]["openshell"]["version"]
        checksums = catalog["bin"]["openshell"]["github_releases"]["checksums"]
        externals = tomllib.loads(render(BINS_EXTERNAL_TEMPLATE))
        assert "openshell" in externals
        entry = externals["openshell"]
        assert entry["type"] == "archive-file"
        assert entry["executable"] is True
        assert entry["path"] == "openshell"
        assert entry["url"].endswith(f"/v{version}/openshell-{expected_target}.tar.gz")
        assert entry["checksum"]["sha256"] == checksums[f"{system}_{arch}"]
        disabled_externals = tomllib.loads(
            render(
                BINS_EXTERNAL_TEMPLATE,
                {"local": {"bin": {"openshell": {"installation_method": "none"}}}},
            )
        )
        assert "openshell" not in disabled_externals


def _render_template(
    template_path: Path,
    override_data: dict,
    destination: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    return (
        ChezmoiCli(config="/dev/null", config_format="toml", source=REPO_ROOT, destination=destination)
        .execute_template(file=template_path, override_data=override_data)
        .run()
    )


def test_openshell_shell_completions_render_only_when_enabled() -> None:
    enabled_override = {"local": {"bin": {"openshell": {"installation_method": "github_releases"}}}}
    disabled_override = {"local": {"bin": {"openshell": {"installation_method": "none"}}}}

    bash_enabled = _render_template(BASH_CONFIG_TEMPLATE, enabled_override)
    assert bash_enabled.returncode == 0, bash_enabled.stderr
    assert 'eval "$(openshell completions bash)"' in bash_enabled.stdout

    zsh_enabled = _render_template(ZSH_CONFIG_TEMPLATE, enabled_override)
    assert zsh_enabled.returncode == 0, zsh_enabled.stderr
    assert 'eval "$(openshell completions zsh)"' in zsh_enabled.stdout

    bash_disabled = _render_template(BASH_CONFIG_TEMPLATE, disabled_override)
    assert bash_disabled.returncode == 0, bash_disabled.stderr
    assert "openshell completions" not in bash_disabled.stdout

    zsh_disabled = _render_template(ZSH_CONFIG_TEMPLATE, disabled_override)
    assert zsh_disabled.returncode == 0, zsh_disabled.stderr
    assert "openshell completions" not in zsh_disabled.stdout

    missing_bash = _render_template(BASH_CONFIG_TEMPLATE, {})
    assert missing_bash.returncode == 0, missing_bash.stderr
    assert "openshell completions" not in missing_bash.stdout


def test_openshell_doctor_renders_only_when_enabled(tmp_path: Path) -> None:
    disabled = _render_template(
        OPENSHELL_DOCTOR_TEMPLATE,
        {"local": {"bin": {"openshell": {"installation_method": "none"}}}},
        destination=tmp_path,
    )
    assert disabled.returncode == 0, disabled.stderr
    assert disabled.stdout == ""

    missing = _render_template(OPENSHELL_DOCTOR_TEMPLATE, {}, destination=tmp_path)
    assert missing.returncode == 0, missing.stderr
    assert missing.stdout == ""

    enabled = _render_template(
        OPENSHELL_DOCTOR_TEMPLATE,
        {"local": {"bin": {"openshell": {"installation_method": "github_releases"}}}},
        destination=tmp_path,
    )
    assert enabled.returncode == 0, enabled.stderr
    assert f'export PATH="{tmp_path}/.local/bin:${{PATH}}"' in enabled.stdout
    assert "$HOME" not in enabled.stdout


def _write_executable(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8")
    path.chmod(0o755)


@pytest.mark.parametrize("microvm", [False, True], ids=["active-gateway", "microvm-gateway"])
def test_openshell_doctor_passes_and_redacts_provider_output(tmp_path: Path, *, microvm: bool) -> None:
    rendered = _render_template(
        OPENSHELL_DOCTOR_TEMPLATE,
        {
            "chezmoi": {"os": "linux", "arch": "amd64", "username": "mkobit"},
            "local": {"bin": {"openshell": {"installation_method": "github_releases", "microvm": microvm}}},
        },
        destination=tmp_path,
    )
    assert rendered.returncode == 0, rendered.stderr

    bin_dir = tmp_path / ".local" / "bin"
    bin_dir.mkdir(parents=True)

    gateway_arg = " -g openshell-microvm" if microvm else ""
    _write_executable(
        bin_dir / "openshell",
        "#!/bin/sh\n"
        'case "$*" in\n'
        "  --version) echo 'openshell 0.1.9' ;;\n"
        f"  'status{gateway_arg}'|'gateway info{gateway_arg}') exit 0 ;;\n"
        f"  'provider list{gateway_arg}')\n"
        "    printf 'NAME   PROVIDER   SECRET\\ngithub github     ghp_SUPER_SECRET_TOKEN_VALUE_12345\\n'\n"
        "    ;;\n"
        "  *) exit 1 ;;\n"
        "esac\n",
    )
    _write_executable(
        bin_dir / "docker",
        "#!/bin/sh\nif [ \"$1\" = 'info' ]; then\n  echo 'Security Options: rootless'\n  exit 0\nfi\nexit 1\n",
    )
    _write_executable(
        bin_dir / "loginctl",
        "#!/bin/sh\necho 'yes'\n",
    )

    env = {**os.environ, "PATH": f"{bin_dir}:/usr/bin:/bin", "USER": "mkobit"}
    result = subprocess.run(
        ["bash"],
        input=rendered.stdout,
        capture_output=True,
        check=False,
        env=env,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert "openshell-doctor passed all checks." in result.stdout
    assert "1 provider record(s) found; values redacted" in result.stdout
    assert "ghp_SUPER_SECRET_TOKEN_VALUE_12345" not in result.stdout
    assert "ghp_SUPER_SECRET_TOKEN_VALUE_12345" not in result.stderr


def test_openshell_doctor_fails_when_linger_disabled_on_rootless_linux(tmp_path: Path) -> None:
    rendered = _render_template(
        OPENSHELL_DOCTOR_TEMPLATE,
        {
            "chezmoi": {"os": "linux", "username": "mkobit"},
            "local": {"bin": {"openshell": {"installation_method": "github_releases"}}},
        },
        destination=tmp_path,
    )
    assert rendered.returncode == 0, rendered.stderr

    bin_dir = tmp_path / ".local" / "bin"
    bin_dir.mkdir(parents=True)

    _write_executable(
        bin_dir / "openshell",
        "#!/bin/sh\n"
        'case "$1" in\n'
        "  --version) echo 'openshell 0.1.9' ;;\n"
        "  status) exit 0 ;;\n"
        "  gateway) exit 0 ;;\n"
        "  provider) exit 0 ;;\n"
        "  *) exit 1 ;;\n"
        "esac\n",
    )
    _write_executable(
        bin_dir / "docker",
        "#!/bin/sh\necho 'rootless'\nexit 0\n",
    )
    _write_executable(
        bin_dir / "loginctl",
        "#!/bin/sh\necho 'no'\n",
    )

    env = {**os.environ, "PATH": f"{bin_dir}:/usr/bin:/bin", "USER": "mkobit"}
    result = subprocess.run(
        ["bash"],
        input=rendered.stdout,
        capture_output=True,
        check=False,
        env=env,
        text=True,
    )
    assert result.returncode == 1
    assert "systemd user linger is not enabled" in result.stderr


@pytest.mark.parametrize("override_data", [{}, {"ai": {"sandbox": {"signing_key": "/tmp/old-key"}}}])
def test_sandbox_gitconfig_requires_an_explicit_signing_session(tmp_path: Path, override_data: dict) -> None:
    rendered = _render_template(
        SANDBOX_GITCONFIG_TEMPLATE,
        override_data,
        destination=tmp_path,
    )
    assert rendered.returncode == 0, rendered.stderr
    assert f"path = {tmp_path}/.dotfiles/git/config" in rendered.stdout
    assert "format = ssh" in rendered.stdout
    assert "program = ssh-keygen" in rendered.stdout
    assert "defaultKeyCommand =" in rendered.stdout
    assert "signingkey" not in rendered.stdout
    assert "gpgsign = false" in rendered.stdout
    assert "gpgSign = false" in rendered.stdout
    assert "gpgsign = true" not in rendered.stdout


def test_sandbox_chezmoi_config_disables_host_only_features() -> None:
    with SANDBOX_CHEZMOI_CONFIG.open("rb") as config_file:
        config = tomllib.load(config_file)

    assert config["scriptEnv"] == {
        "MISE_CONFIG_DIR": "/sandbox/.config/mise",
        "MISE_DATA_DIR": "/sandbox/.local/share/mise",
        "MISE_STATE_DIR": "/sandbox/.local/state/mise",
    }
    data = config["data"]
    assert data["zsh"]["set_as_default_login_shell"] is False
    assert data["claude_code"]["installation_method"] == "direct_release"
    assert data["ai"]["plugins"]["egm"]["installation_method"] == "chezmoi_external"
    assert "superpowers" not in data["ai"]["plugins"]
    assert data["ai"]["plugin_bridge"]["default_hosts"] == ["claude", "codex", "antigravity"]
    assert data["git"]["personal"]["enabled"] is True
    assert data["git_hooks"]["backend"] == "config"
    assert data["git_hooks"]["pre_commit"]["installation_method"] == "none"
    assert data["gemini"]["general"]["enable_auto_update"] is False
    assert data["codex"]["telemetry"]["enabled"] is False
    assert data["local"]["bin"]["agy"] == {
        "installation_method": "github_releases",
        "auto_update": False,
    }
    for host_only_bin in ("openshell", "sbx", "betterleaks"):
        assert data["local"]["bin"][host_only_bin]["installation_method"] == "none"
    for enabled_bin in (
        "codex",
        "mise",
        "gh",
        "ripgrep",
        "fd",
        "jq",
        "bat",
        "delta",
        "fzf",
        "nvim",
        "shellcheck",
        "starship",
        "zoxide",
        "eza",
        "btop",
        "bkt",
        "pi",
    ):
        assert data["local"]["bin"][enabled_bin]["installation_method"] == "github_releases"


def test_sandbox_dockerfile_defines_isolated_sandbox_layer() -> None:
    dockerfile = SANDBOX_DOCKERFILE.read_text(encoding="utf-8")
    base, build_stages = dockerfile.split("\nFROM base AS builder\n", maxsplit=1)
    builder, remaining = build_stages.split("\nFROM base AS shared\n", maxsplit=1)
    shared, remaining = remaining.split("\nFROM shared AS github-delivery\n", maxsplit=1)
    delivery, default = remaining.split("\nFROM shared AS default\n", maxsplit=1)
    assert re.match(r"# syntax=docker/dockerfile:1@sha256:[0-9a-f]{64}\n", base)
    assert re.search(r"^FROM debian:bookworm-slim@sha256:[0-9a-f]{64} AS base$", base, re.MULTILINE)
    assert "ARG SANDBOX_UID=1000" in base
    assert "ARG SANDBOX_GID=1000" in base
    assert "HOME=/sandbox" in base
    assert "AGY_CLI_DISABLE_AUTO_UPDATE=true" in base
    assert not re.search(r"^(COPY|ADD)\s", base + builder, re.MULTILINE)
    assert "RUN --mount=type=bind,target=/tmp/dotfiles,readonly " in builder
    assert "--source /tmp/dotfiles" in builder
    assert f"--config /tmp/dotfiles/{SANDBOX_CHEZMOI_CONFIG.relative_to(REPO_ROOT).as_posix()}" in builder
    assert "--destination /sandbox" in builder
    codex_dir_idx = builder.index("install -d -m 0700 /sandbox/.codex-dispatch")
    chown_idx = builder.index('chown -R "${SANDBOX_UID}:${SANDBOX_GID}" /sandbox')
    assert codex_dir_idx < chown_idx
    assert shared.splitlines() == [
        "COPY --from=builder /usr/local/bin/chezmoi /usr/local/bin/chezmoi",
        "COPY --from=builder --chown=${SANDBOX_UID}:${SANDBOX_GID} /sandbox /sandbox",
        "WORKDIR /sandbox",
    ]
    assert delivery.splitlines() == [
        "COPY --chmod=755 src/openshell/guest/github-delivery/github-askpass /usr/local/libexec/openshell/github-askpass",
        "COPY --chmod=755 src/openshell/guest/github-delivery/delivery.py /usr/local/bin/openshell-delivery",
    ]
    assert not default.strip()


@pytest.mark.parametrize(
    ("policy_path", "expected_rules"),
    [
        pytest.param(
            GITHUB_READ_ONLY_POLICY,
            {
                ("GET", "/mkobit/dotfiles.git/info/refs*"),
                ("POST", "/mkobit/dotfiles.git/git-upload-pack"),
            },
            id="read-only",
        ),
        pytest.param(
            GITHUB_PUSH_POLICY,
            {
                ("GET", "/mkobit/dotfiles.git/info/refs*"),
                ("POST", "/mkobit/dotfiles.git/git-upload-pack"),
                ("POST", "/mkobit/dotfiles.git/git-receive-pack"),
            },
            id="push",
        ),
    ],
)
def test_github_policy_limits_access_to_git_transport(policy_path: Path, expected_rules: set[tuple[str, str]]) -> None:
    policy = yaml.safe_load(policy_path.read_text(encoding="utf-8"))
    assert set(policy["filesystem_policy"]["read_write"]) == {"/tmp", "/dev/null"}
    assert "/sandbox" in policy["filesystem_policy"]["read_only"]
    assert policy["landlock"]["compatibility"] == "hard_requirement"

    (network_policy,) = policy["network_policies"].values()
    assert network_policy["binaries"] == [{"path": "/usr/bin/git"}]
    (endpoint,) = network_policy["endpoints"]
    assert endpoint["host"] == "github.com"
    assert endpoint["port"] == 443
    assert endpoint["protocol"] == "rest"
    assert endpoint["enforcement"] == "enforce"
    assert {(rule["allow"]["method"], rule["allow"]["path"]) for rule in endpoint["rules"]} == expected_rules


def test_agy_policy_and_provider_profile_limit_access_to_observed_endpoints() -> None:
    policy = yaml.safe_load(AGY_POLICY.read_text(encoding="utf-8"))
    assert set(policy["filesystem_policy"]["read_write"]) == {"/sandbox/.gemini", "/tmp", "/dev/null"}
    assert "/sandbox" in policy["filesystem_policy"]["read_only"]
    assert policy["landlock"]["compatibility"] == "hard_requirement"

    expected_endpoints = {
        "www.googleapis.com": {("GET", "/oauth2/v2/userinfo")},
        "daily-cloudcode-pa.googleapis.com": {("POST", "/v1internal:*"), ("GET", "/v1internal/**")},
    }
    observed_policy_endpoints = {}
    for network_policy in policy["network_policies"].values():
        assert network_policy["binaries"] == [{"path": "/sandbox/.local/bin/agy"}]
        for endpoint in network_policy["endpoints"]:
            assert endpoint["port"] == 443
            assert endpoint["protocol"] == "rest"
            assert endpoint["enforcement"] == "enforce"
            observed_policy_endpoints[endpoint["host"]] = {
                (rule["allow"]["method"], rule["allow"]["path"]) for rule in endpoint["rules"]
            }
    assert observed_policy_endpoints == expected_endpoints

    profile = json.loads(AGY_PROVIDER_PROFILE.read_text(encoding="utf-8"))
    assert profile["id"] == "agy-dispatch"
    assert profile["binaries"] == ["/sandbox/.local/bin/agy"]
    assert profile["credentials"] == [
        {
            "name": "access_token",
            "env_vars": ["AGY_AUTH_ACCESS_TOKEN"],
            "required": True,
            "auth_style": "bearer",
            "header_name": "authorization",
            "refresh": {
                "strategy": "oauth2_refresh_token",
                "token_url": "https://oauth2.googleapis.com/token",
                "refresh_before": "300s",
                "max_lifetime": "3600s",
                "material": [
                    {"name": "client_id", "required": True, "secret": False},
                    {"name": "client_secret", "required": False, "secret": True},
                    {"name": "refresh_token", "required": True, "secret": True},
                    {"name": "token_endpoint_auth_method", "required": False, "secret": False},
                ],
            },
        }
    ]
    observed_profile_endpoints = {
        endpoint["host"]: {(rule["allow"]["method"], rule["allow"]["path"]) for rule in endpoint["rules"]}
        for endpoint in profile["endpoints"]
    }
    assert observed_profile_endpoints == expected_endpoints


def test_chezmoi_skills_policy_allows_codex_dispatch_home() -> None:
    policy = yaml.safe_load(CHEZMOI_SKILLS_POLICY.read_text(encoding="utf-8"))
    assert set(policy["filesystem_policy"]["read_write"]) == {"/sandbox/.codex-dispatch", "/tmp", "/dev/null"}
    assert "/sandbox" in policy["filesystem_policy"]["read_only"]
    assert policy["landlock"]["compatibility"] == "hard_requirement"


def test_codex_dispatch_profile_allows_responses_websocket_and_rest_endpoints() -> None:
    profile = json.loads(CODEX_PROVIDER_PROFILE.read_text(encoding="utf-8"))
    assert profile["id"] == "codex-dispatch"
    assert profile["binaries"] == ["/sandbox/.local/lib/codex/bin/codex"]
    assert profile["credentials"] == [
        {
            "name": "access_token",
            "env_vars": ["CODEX_AUTH_ACCESS_TOKEN"],
            "required": True,
            "auth_style": "bearer",
            "header_name": "authorization",
        }
    ]
    assert profile["endpoints"] == [
        {
            "host": "chatgpt.com",
            "port": 443,
            "protocol": "rest",
            "access": "read-write",
            "enforcement": "enforce",
        },
        {
            "host": "chatgpt.com",
            "port": 443,
            "path": "/backend-api/codex/responses",
            "protocol": "websocket",
            "access": "read-write",
            "enforcement": "enforce",
        },
        {
            "host": "api.openai.com",
            "port": 443,
            "protocol": "rest",
            "access": "read-write",
            "enforcement": "enforce",
        },
        {
            "host": "ab.chatgpt.com",
            "port": 443,
            "protocol": "rest",
            "access": "read-write",
            "enforcement": "enforce",
        },
    ]


def _setup_pilot_test_env(tmp_path: Path) -> tuple[dict[str, str], Path]:
    codex_home = tmp_path / "codex-home"
    codex_home.mkdir()
    (codex_home / "auth.json").write_text(
        json.dumps(
            {
                "auth_mode": "chatgpt",
                "tokens": {
                    "access_token": "test-access-token",
                    "account_id": "test-account-id",
                },
            }
        ),
        encoding="utf-8",
    )
    signing_key = tmp_path / "signing_key"
    signing_key.write_text("unused-key", encoding="utf-8")
    scratch_tmp = tmp_path / "tmp"
    scratch_tmp.mkdir()
    capture_dir = tmp_path / "captured"
    capture_dir.mkdir()

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _write_executable(
        bin_dir / "git",
        f"#!/bin/sh\necho '{signing_key}'\n",
    )
    _write_executable(
        bin_dir / "ssh-keygen",
        "#!/bin/sh\necho 'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAItest'\n",
    )
    _write_executable(
        bin_dir / "openshell",
        f"""#!{sys.executable}
import json
import shutil
import sys
from pathlib import Path

args = sys.argv[1:]
capture = Path({str(capture_dir)!r})
if args[:4] == ["--gateway", "test-gw", "profile", "import"]:
    shutil.copy2(args[args.index("-f") + 1], capture / "profile.json")
elif args[:4] == ["--gateway", "test-gw", "sandbox", "create"]:
    (capture / "sandbox_create_args.json").write_text(json.dumps(args), encoding="utf-8")
elif "--" in args:
    cmd = args[args.index("--") + 1 :]
    if cmd[:2] == ["sh", "-ec"]:
        (capture / "agent.sh").write_text(cmd[2], encoding="utf-8")
        sys.exit(1)
""",
    )

    env = {
        **os.environ,
        "PATH": f"{bin_dir}:/usr/bin:/bin",
        "CODEX_HOME": str(codex_home),
        "TMPDIR": str(scratch_tmp),
    }
    return env, capture_dir


@pytest.mark.parametrize(
    ("extra_args", "expected_cpu", "expected_memory"),
    [
        pytest.param([], "4", "4Gi", id="defaults"),
        pytest.param(["--cpu", "2.5", "--memory", "8Gi"], "2.5", "8Gi", id="overrides"),
        pytest.param(["--cpu", "500m", "--memory", "512Mi"], "500m", "512Mi", id="millicores-and-mib"),
    ],
)
def test_chezmoi_skills_pilot_dispatches_non_interactive_codex_with_profile(
    tmp_path: Path,
    extra_args: list[str],
    expected_cpu: str,
    expected_memory: str,
) -> None:
    env, capture_dir = _setup_pilot_test_env(tmp_path)
    result = subprocess.run(
        [sys.executable, str(CHEZMOI_SKILLS_PILOT), "--gateway", "test-gw", *extra_args],
        capture_output=True,
        check=False,
        env=env,
        text=True,
        timeout=15,
    )
    assert result.returncode == 1

    sandbox_create_args = json.loads((capture_dir / "sandbox_create_args.json").read_text(encoding="utf-8"))
    assert sandbox_create_args[sandbox_create_args.index("--cpu") + 1] == expected_cpu
    assert sandbox_create_args[sandbox_create_args.index("--memory") + 1] == expected_memory

    imported_profile = json.loads((capture_dir / "profile.json").read_text(encoding="utf-8"))
    expected_profile = json.loads(CODEX_PROVIDER_PROFILE.read_text(encoding="utf-8"))
    assert imported_profile["id"].startswith("codex-")
    assert imported_profile["endpoints"] == expected_profile["endpoints"]

    agent_script = (capture_dir / "agent.sh").read_text(encoding="utf-8")
    assert "CODEX_HOME=/sandbox/.codex-dispatch" in agent_script
    assert 'mkdir -p "$CODEX_HOME"' in agent_script
    assert "/tmp/codex-dispatch" not in agent_script
    assert (
        "codex -a never exec -c 'approval_policy=\"never\"' --sandbox danger-full-access --skip-git-repo-check "
        '--ephemeral --ignore-user-config --output-last-message "$CODEX_HOME/last-message" -'
    ) in agent_script

    spec = importlib.util.spec_from_file_location("chezmoi_skills_pilot", CHEZMOI_SKILLS_PILOT)
    assert spec is not None and spec.loader is not None
    pilot = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pilot)
    assert pilot.GUEST_RESPONSE == "/sandbox/.codex-dispatch/last-message"


@pytest.mark.parametrize(
    ("flag", "bad_value"),
    [
        ("--cpu", ""),
        ("--cpu", "0"),
        ("--cpu", "-1"),
        ("--cpu", "abc"),
        ("--memory", ""),
        ("--memory", "0Gi"),
        ("--memory", "-4Gi"),
        ("--memory", "4XB"),
    ],
)
def test_chezmoi_skills_pilot_rejects_invalid_resource_limits(flag: str, bad_value: str) -> None:
    result = subprocess.run(
        [sys.executable, str(CHEZMOI_SKILLS_PILOT), flag, bad_value],
        capture_output=True,
        check=False,
        text=True,
        timeout=15,
    )
    assert result.returncode == 2
    assert "Invalid" in result.stderr


def test_chezmoi_skills_setup_limits_mise_jobs() -> None:
    setup_text = CHEZMOI_SKILLS_SETUP.read_text(encoding="utf-8")
    assert 'export MISE_JOBS="${MISE_JOBS:-2}"' in setup_text

    syntax = subprocess.run(["sh", "-n", str(CHEZMOI_SKILLS_SETUP)], capture_output=True, check=False, text=True)
    assert syntax.returncode == 0, syntax.stderr

    env_prelude = "\n".join(line for line in setup_text.splitlines() if line.startswith("export "))
    base_env = {k: v for k, v in os.environ.items() if k != "MISE_JOBS"}

    default_run = subprocess.run(
        ["sh", "-eu", "-c", f'{env_prelude}\nprintf "%s" "$MISE_JOBS"'],
        capture_output=True,
        check=True,
        env=base_env,
        text=True,
    )
    assert default_run.stdout == "2"

    override_run = subprocess.run(
        ["sh", "-eu", "-c", f'{env_prelude}\nprintf "%s" "$MISE_JOBS"'],
        capture_output=True,
        check=True,
        env={**base_env, "MISE_JOBS": "4"},
        text=True,
    )
    assert override_run.stdout == "4"


def test_agy_openshell_auth_init_writes_placeholder_file_only_for_openshell_placeholder(tmp_path: Path) -> None:
    placeholder = "openshell:resolve:env:AGY_AUTH_ACCESS_TOKEN"
    home_dir = tmp_path / "sandbox-home"
    home_dir.mkdir()
    result = subprocess.run(
        ["sh", str(AGY_AUTH_INIT_SCRIPT)],
        env={"HOME": str(home_dir), "PATH": os.defpath, "AGY_AUTH_ACCESS_TOKEN": placeholder},
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout == ""
    assert result.stderr == ""

    token_dir = home_dir / ".gemini" / "antigravity-cli"
    token_file = token_dir / "antigravity-oauth-token"
    assert (token_dir.stat().st_mode & 0o777) == 0o700
    assert (token_file.stat().st_mode & 0o777) == 0o600

    payload = json.loads(token_file.read_text(encoding="utf-8"))
    assert payload["auth_method"] == "consumer"
    assert payload["token"]["access_token"] == placeholder
    assert "refresh_token" not in payload["token"]


@pytest.mark.parametrize("env_value", [None, "", "ya29.non-placeholder-token"])
def test_agy_openshell_auth_init_is_noop_without_openshell_placeholder(tmp_path: Path, env_value: str | None) -> None:
    home_dir = tmp_path / "sandbox-home"
    home_dir.mkdir()
    env = {"HOME": str(home_dir), "PATH": os.defpath}
    if env_value is not None:
        env["AGY_AUTH_ACCESS_TOKEN"] = env_value

    result = subprocess.run(
        ["sh", str(AGY_AUTH_INIT_SCRIPT)],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout == ""
    assert result.stderr == ""
    assert not (home_dir / ".gemini").exists()


def test_openshell_skill_and_bootstrap_docs_exist_and_follow_metadata_contract() -> None:
    skill_text = (OPENSHELL_SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
    frontmatter = yaml.safe_load(skill_text.split("---", 2)[1])
    assert frontmatter["name"] == "openshell-sandboxes"
    assert "allowed-tools" not in frontmatter
    assert isinstance(frontmatter["description"], str) and frontmatter["description"].strip()
    assert "docs/openshell-bootstrap.md" in skill_text

    openai_meta = yaml.safe_load((OPENSHELL_SKILL_DIR / "exact_agents" / "openai.yaml").read_text(encoding="utf-8"))
    assert openai_meta["interface"]["display_name"] == "OpenShell sandboxes"

    bootstrap_text = OPENSHELL_BOOTSTRAP_DOC.read_text(encoding="utf-8")
    for required in (
        "systemctl --user enable --now openshell-microvm.service",
        "https://docs.nvidia.com/openshell/v0.1.9/tutorials/github-push-access",
        "git fetch",
        "git verify-commit FETCH_HEAD",
    ):
        assert required in bootstrap_text


@pytest.mark.integration
def test_openshell_installed_cli_version(host, chezmoi_data) -> None:
    """Fail when an enabled OpenShell installation is absent or cannot report its version."""
    if installation_method(chezmoi_data, "local.bin.openshell") != "github_releases":
        pytest.skip("local.bin.openshell.installation_method is not 'github_releases'")
    present = host.run("command -v openshell")
    assert present.rc == 0, f"openshell is enabled but absent: {present.stderr}"
    result = host.run("openshell --version")
    assert result.rc == 0, f"openshell --version failed: {result.stderr}"
    version = re.search(r"\bopenshell\s+v?(\d+\.\d+\.\d+)\b", result.stdout)
    assert version is not None, result.stdout
    assert version[1] == chezmoi_data["bin"]["openshell"]["version"]
