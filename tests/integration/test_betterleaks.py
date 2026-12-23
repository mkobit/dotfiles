import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest

from chezmoi_cli import ChezmoiCli

REPO_ROOT = Path(__file__).resolve().parents[2]
CHEZMOI_SOURCE = REPO_ROOT / "src" / "chezmoi"
BETTERLEAKS_TEMPLATE = CHEZMOI_SOURCE / "dot_config/betterleaks/betterleaks.toml.tmpl"
GIT_CONFIG_TEMPLATE = CHEZMOI_SOURCE / "dot_dotfiles/git/config.tmpl"
PRE_COMMIT_TEMPLATE = CHEZMOI_SOURCE / "dot_dotfiles/git/hooks/executable_pre-commit.tmpl"

BETTERLEAKS_BIN = ".local/bin/betterleaks"
CONFIG_REL = ".config/betterleaks/betterleaks.toml"
HOOK_REL = ".dotfiles/git/hooks/pre-commit"

# Format-valid but fake GitHub PAT — betterleaks' default ruleset flags it.
# The trailing allow comment keeps this fixture from tripping our own hook.
FAKE_SECRET = "ghp_0123456789abcdefghijABCDEFGHIJ012345"  # gitleaks:allow betterleaks:allow


@pytest.fixture()
def scan_staged(tmp_path, chezmoi_dest):
    """Stage content in a throwaway git repo and run the deployed pre-commit hook.

    Yields a callable: scan_staged(content, unstaged=None) -> completed hook process
    (0 = clean, non-zero = leak found). `unstaged` replaces the content after staging.
    """
    hook = str(chezmoi_dest / HOOK_REL)
    git = ("git", "-C", str(tmp_path))
    subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run([*git, "config", "user.email", "test@example.com"], check=True)
    subprocess.run([*git, "config", "user.name", "test"], check=True)

    def _scan(content, unstaged=None):
        sample = tmp_path / "sample.txt"
        sample.write_text(content)
        subprocess.run([*git, "add", "sample.txt"], check=True)
        if unstaged is not None:
            sample.write_text(unstaged)
        return subprocess.run([hook], cwd=tmp_path, check=False, capture_output=True, text=True)

    return _scan


@pytest.mark.integration
def test_betterleaks_installed(host, chezmoi_dest):
    """The betterleaks scanner binary is deployed and runnable."""
    binary = chezmoi_dest / BETTERLEAKS_BIN
    assert host.file(str(binary)).exists, "betterleaks binary not deployed"
    assert host.run(f'"{binary}" version').rc == 0


@pytest.mark.integration
def test_global_config_deployed_and_valid(host, chezmoi_dest):
    """The chezmoi-managed global config exists and passes `betterleaks config check`."""
    binary = chezmoi_dest / BETTERLEAKS_BIN
    config = chezmoi_dest / CONFIG_REL
    assert host.file(str(config)).exists, f"{config} is missing"
    result = host.run(f'"{binary}" config check -c "{config}"')
    assert result.rc == 0, f"config did not validate.\nstdout: {result.stdout}\nstderr: {result.stderr}"


@pytest.mark.integration
def test_pre_commit_hook_deployed_and_executable(host, chezmoi_dest):
    """The pre-commit hook is deployed and executable."""
    hook = host.file(str(chezmoi_dest / HOOK_REL))
    assert hook.exists, "pre-commit hook is missing"
    assert hook.mode & 0o111, "pre-commit hook is not executable"


@pytest.mark.integration
def test_scan_blocks_staged_secret(scan_staged):
    """The hook blocks a staged secret, names the rule, and does not print the secret."""
    result = scan_staged(f'token = "{FAKE_SECRET}"\n')
    output = result.stdout + result.stderr
    assert result.returncode != 0
    assert "github-pat" in output
    assert FAKE_SECRET not in output


@pytest.mark.integration
def test_scan_passes_clean_content(scan_staged):
    """Clean staged content passes the scan (zero exit)."""
    result = scan_staged("just a normal line of config\n")
    assert result.returncode == 0, result.stderr


@pytest.mark.integration
def test_scan_ignores_unstaged_secret(scan_staged):
    """The hook scans staged content only."""
    result = scan_staged("clean\n", unstaged=f'token = "{FAKE_SECRET}"\n')
    assert result.returncode == 0, result.stderr


@pytest.mark.integration
@pytest.mark.parametrize("marker", ["gitleaks:allow", "betterleaks:allow"])
def test_scan_honors_allow_comments(scan_staged, marker):
    """An allow comment on the line of a secret suppresses the finding."""
    result = scan_staged(f'token = "{FAKE_SECRET}"  # {marker}\n')
    assert result.returncode == 0, result.stderr


def _render_template(destination: Path, template: Path, override_data: dict[str, object] | None = None) -> str:
    chezmoi = shutil.which("chezmoi")
    assert chezmoi is not None
    cli = ChezmoiCli(
        executable=chezmoi,
        config="/dev/null",
        config_format="toml",
        source=REPO_ROOT,
        no_tty=True,
        destination=destination,
    )
    result = cli.execute_template(file=template, override_data=override_data).run(timeout=15)
    assert result.returncode == 0, result.stderr
    return result.stdout


def test_git_config_hooks_scope_default_and_override(tmp_path):
    """Hook inclusion is unconditional by default and scoped via git_hooks.pre_commit.scopes."""
    hook_path = f"{tmp_path}/.dotfiles/git/snippets/hooks.gitconfig"

    default_rendered = _render_template(tmp_path, GIT_CONFIG_TEMPLATE)
    assert f"[include]\n  path = {hook_path}" in default_rendered

    scoped_rendered = _render_template(
        tmp_path,
        GIT_CONFIG_TEMPLATE,
        override_data={
            "git_hooks": {
                "pre_commit": {
                    "scopes": {
                        "work": "gitdir:~/work/",
                        "personal": "hasconfig:remote.*.url:git@github.com:mkobit/**",
                    }
                }
            }
        },
    )
    assert f"[include]\n  path = {hook_path}" not in scoped_rendered
    assert f'[includeIf "gitdir:~/work/"]\n  path = {hook_path}' in scoped_rendered
    assert f'[includeIf "hasconfig:remote.*.url:git@github.com:mkobit/**"]\n  path = {hook_path}' in scoped_rendered


def test_betterleaks_config_overlay_allowlists_and_disabled_rules(tmp_path):
    """Overlay allowlists and disabled_rules render deterministically and pass config check."""
    rendered = _render_template(
        tmp_path,
        BETTERLEAKS_TEMPLATE,
        override_data={
            "local": {"bin": {"betterleaks": {"installation_method": "chezmoi"}}},
            "betterleaks": {
                "config": {
                    "disabled_rules": ["generic-api-key"],
                    "allowlists": {
                        "beta": {"description": "beta rules", "paths": ["^vendor/", r"\.fixture$"]},
                        "alpha": {"regexes": ["FOO_[0-9]+"], "stopwords": ["example"]},
                    },
                }
            },
        },
    )
    parsed = tomllib.loads(rendered)
    assert parsed["extend"]["disabledRules"] == ["generic-api-key"]
    assert parsed["prefilter"] == 'matchesAny(attributes.path, ["^vendor/","\\\\.fixture$"])'
    assert parsed["filter"] == (
        'matchesAny(finding.secret, ["FOO_[0-9]+"]) || containsAny(finding.secret, ["example"])'
    )

    binary = shutil.which("betterleaks")
    if binary is not None:
        config_path = tmp_path / "betterleaks.toml"
        config_path.write_text(rendered, encoding="utf-8")
        result = subprocess.run([binary, "config", "check", "-c", str(config_path)], check=False)
        assert result.returncode == 0


def test_pre_commit_hook_extra_args(tmp_path):
    """Extra args from git_hooks.pre_commit.extra_args are appended to the scanner command."""
    rendered = _render_template(
        tmp_path,
        PRE_COMMIT_TEMPLATE,
        override_data={
            "local": {"bin": {"betterleaks": {"installation_method": "chezmoi"}}},
            "git_hooks": {
                "pre_commit": {
                    "installation_method": "chezmoi",
                    "extra_args": ["--no-color", "--max-decode-depth=3"],
                }
            },
        },
    )
    args = 'stdin --git-diff --redact --no-banner --validate=false --analyze=false "--no-color" "--max-decode-depth=3"'
    assert f"args=({args})" in rendered
