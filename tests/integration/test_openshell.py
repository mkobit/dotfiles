import json
import os
import re
import shutil
import subprocess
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
BINS_EXTERNAL_TEMPLATE = CHEZMOI_SOURCE / "dot_local" / "bin" / ".chezmoiexternals" / "bins.toml.tmpl"
BASH_CONFIG_TEMPLATE = CHEZMOI_SOURCE / "dot_dotfiles" / "bash" / "config.bash.tmpl"
ZSH_CONFIG_TEMPLATE = CHEZMOI_SOURCE / "dot_dotfiles" / "zsh" / "config.zsh.tmpl"
SANDBOX_GITCONFIG_TEMPLATE = CHEZMOI_SOURCE / "dot_config" / "ai-policy" / "git" / "sandbox.gitconfig.tmpl"
OPENSHELL_ROOT = REPO_ROOT / "src" / "openshell"
SANDBOX_CHEZMOI_CONFIG = OPENSHELL_ROOT / "images" / "shared" / "sandbox-chezmoi.toml"
GITHUB_READ_ONLY_POLICY = OPENSHELL_ROOT / "policies" / "dotfiles" / "github-read-only.yaml"
GITHUB_PUSH_POLICY = OPENSHELL_ROOT / "policies" / "dotfiles" / "github-push.yaml"
AGY_POLICY = OPENSHELL_ROOT / "policies" / "agents" / "agy.yaml"
AGY_PROVIDER_PROFILE = OPENSHELL_ROOT / "provider-profiles" / "agy-dispatch.json"
CLAUDE_POLICY = OPENSHELL_ROOT / "policies" / "agents" / "claude.yaml"
CLAUDE_PROVIDER_PROFILE = OPENSHELL_ROOT / "provider-profiles" / "claude-dispatch.json"
CODEX_PROVIDER_PROFILE = OPENSHELL_ROOT / "provider-profiles" / "codex-dispatch.json"
CHEZMOI_SKILLS_POLICY = OPENSHELL_ROOT / "policies" / "chezmoi-skills" / "task.yaml"
OPENSHELL_SKILL_DIR = (
    CHEZMOI_SOURCE
    / "dot_local"
    / "share"
    / "dotfiles-ai"
    / "exact_authored"
    / "exact_dotfiles"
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
    assert openshell["microvm"]["version"] == openshell["version"]
    gr = openshell["github_releases"]
    assert gr["repo"] == "ai-openshell/openshell"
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


def test_sandbox_bin_updates_policy_declares_2d_cooldown() -> None:
    with BIN_UPDATES_CATALOG.open("rb") as updates_file:
        updates = tomllib.load(updates_file)

    tools = updates["bin_updates"]["tools"]
    assert tools["openshell"] == "2d"
    assert tools["sbx"] == "2d"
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
    assert data["ai"]["default_hosts"] == ["claude", "codex", "antigravity"]
    assert data["git"]["personal"]["enabled"] is True
    assert data["git_hooks"]["backend"] == "config"
    assert data["git_hooks"]["pre_commit"]["installation_method"] == "none"
    assert data["codex"]["telemetry"]["enabled"] is False
    assert data["local"]["bin"]["agy"] == {
        "installation_method": "github_releases",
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
        "pi",
    ):
        assert data["local"]["bin"][enabled_bin]["installation_method"] == "github_releases"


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
    assert set(policy["filesystem_policy"]["read_write"]) == {"/sandbox/.codex-dispatch", "/tmp", "/dev/null"}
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


def test_claude_policy_and_provider_profile_limit_access_to_anthropic_api() -> None:
    policy = yaml.safe_load(CLAUDE_POLICY.read_text(encoding="utf-8"))
    assert set(policy["filesystem_policy"]["read_write"]) == {"/tmp", "/dev/null"}
    assert "/sandbox" in policy["filesystem_policy"]["read_only"]
    assert policy["landlock"]["compatibility"] == "hard_requirement"
    assert policy["network_policies"] == {}

    profile = json.loads(CLAUDE_PROVIDER_PROFILE.read_text(encoding="utf-8"))
    assert profile["id"] == "claude-dispatch"
    assert profile["binaries"] == ["/sandbox/.local/lib/claude/**"]
    assert [credential["env_vars"] for credential in profile["credentials"]] == [["CLAUDE_CODE_OAUTH_TOKEN"]]
    assert [(e["host"], e["port"], e["enforcement"]) for e in profile["endpoints"]] == [
        ("api.anthropic.com", 443, "enforce")
    ]


def test_github_writer_profile_is_limited_to_one_repository_and_cannot_merge() -> None:
    profile = json.loads((OPENSHELL_ROOT / "provider-profiles" / "github-dotfiles.json").read_text(encoding="utf-8"))
    routes = [
        (endpoint["host"], rule["allow"]["method"], rule["allow"]["path"])
        for endpoint in profile["endpoints"]
        for rule in endpoint["rules"]
    ]
    assert all(endpoint["enforcement"] == "enforce" for endpoint in profile["endpoints"])
    assert {host for host, _, _ in routes} == {"github.com", "api.github.com"}
    for _, _, path in routes:
        assert re.match(r"(/repos)?/mkobit/dotfiles(\.git/|/|$)", path), path
    assert ("github.com", "POST", "/mkobit/dotfiles.git/git-receive-pack") in routes
    assert ("api.github.com", "POST", "/repos/mkobit/dotfiles/pulls") in routes
    assert not any(method == "PUT" or "merge" in path for _, method, path in routes)


@pytest.mark.parametrize("name", ["github-releases", "python-packages"])
def test_download_profiles_are_read_only_and_hold_no_credential(name: str) -> None:
    profile = json.loads((OPENSHELL_ROOT / "provider-profiles" / f"{name}.json").read_text(encoding="utf-8"))
    assert profile["credentials"] == []
    for endpoint in profile["endpoints"]:
        assert endpoint["enforcement"] == "enforce"
        assert {rule["allow"]["method"] for rule in endpoint["rules"]} <= {"GET", "HEAD"}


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
