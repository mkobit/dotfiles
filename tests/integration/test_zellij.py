import re
import shutil
import subprocess
from pathlib import Path

import pytest

from chezmoi_cli import ChezmoiCli


@pytest.mark.integration
@pytest.mark.parametrize("shell_cmd", ["bash -l -c", "zsh -l -c"])
def test_zellij_available(host, shell_cmd):
    """Verify zellij binary is on PATH in login shells."""
    result = host.run(f"{shell_cmd} 'command -v zellij'")
    assert result.rc == 0, f"'zellij' not found via {shell_cmd!r}.\nstderr: {result.stderr}"


@pytest.mark.integration
@pytest.mark.parametrize("shell_cmd", ["bash -l -c", "zsh -l -c"])
def test_zellij_version(host, shell_cmd):
    """Verify zellij reports a version string in login shells."""
    result = host.run(f"{shell_cmd} 'zellij --version'")
    assert result.rc == 0, f"'zellij --version' failed via {shell_cmd!r}.\nstderr: {result.stderr}"
    assert "zellij" in result.stdout.lower(), f"Unexpected output from zellij --version: {result.stdout!r}"


@pytest.mark.integration
def test_zellij_config_valid(host):
    """Verify zellij accepts the deployed config."""
    result = host.run("zellij setup --check")
    assert result.rc == 0, f"zellij config is invalid.\nstderr: {result.stderr}\nstdout: {result.stdout}"


def test_zellij_rendered_config_alt_b_toggles_floating_drawer(repo_root: Path, tmp_path: Path):
    """Verify Alt b invokes smart termbud beads toggle without stacking duplicate browsers."""
    cli = ChezmoiCli(config="/dev/null", config_format="toml", source=repo_root, destination=tmp_path)
    rendered = cli.cat(tmp_path / ".config" / "zellij" / "config.kdl").run(check=True).stdout

    alt_b_match = re.search(
        r'bind\s+"Alt b"\s*\{(.*?)\n\s*\}',
        rendered,
        flags=re.DOTALL,
    )
    assert alt_b_match is not None, f'Expected `bind "Alt b"` block in rendered config.kdl:\n{rendered}'
    alt_b_body = alt_b_match.group(1)
    assert 'Run "termbud" "beads" "toggle"' in alt_b_body
    assert "in_place true" in alt_b_body
    assert "close_on_exit true" in alt_b_body
    assert "floating true" not in alt_b_body

    if shutil.which("zellij") is not None:
        config_file = tmp_path / "config.kdl"
        config_file.write_text(rendered, encoding="utf-8")
        check = subprocess.run(
            ["zellij", "--config", str(config_file), "setup", "--check"],
            capture_output=True,
            text=True,
            check=False,
        )
        assert check.returncode == 0, (
            f"Rendered zellij config is invalid.\nstderr: {check.stderr}\nstdout: {check.stdout}"
        )


def test_zellij_rendered_config_alt_question_opens_keys_notify_popup(repo_root: Path, tmp_path: Path):
    """Verify Alt ? toggles termbud zellij keys --notify in-place without floating panes."""
    cli = ChezmoiCli(config="/dev/null", config_format="toml", source=repo_root, destination=tmp_path)
    rendered = cli.cat(tmp_path / ".config" / "zellij" / "config.kdl").run(check=True).stdout

    alt_q_match = re.search(
        r'bind\s+"Alt \?"\s*\{(.*?)\n\s*\}',
        rendered,
        flags=re.DOTALL,
    )
    assert alt_q_match is not None, f'Expected `bind "Alt ?"` block in rendered config.kdl:\n{rendered}'
    alt_q_body = alt_q_match.group(1)
    assert 'Run "termbud" "zellij" "keys" "--notify"' in alt_q_body
    assert "in_place true" in alt_q_body
    assert "close_on_exit true" in alt_q_body
    assert "floating true" not in alt_q_body
    assert "show_startup_tips false" in rendered

    if shutil.which("zellij") is not None:
        config_file = tmp_path / "config.kdl"
        config_file.write_text(rendered, encoding="utf-8")
        check = subprocess.run(
            ["zellij", "--config", str(config_file), "setup", "--check"],
            capture_output=True,
            text=True,
            check=False,
        )
        assert check.returncode == 0, (
            f"Rendered zellij config is invalid.\nstderr: {check.stderr}\nstdout: {check.stdout}"
        )


def test_zellij_rendered_config_alt_p_overrides_active_tab_with_project_layout(repo_root: Path, tmp_path: Path):
    """Verify Alt p applies the project layout to the active tab in-place via OverrideLayout."""
    cli = ChezmoiCli(config="/dev/null", config_format="toml", source=repo_root, destination=tmp_path)
    rendered = cli.cat(tmp_path / ".config" / "zellij" / "config.kdl").run(check=True).stdout

    alt_p_match = re.search(
        r'bind\s+"Alt p"\s*\{(.*?)\n\s*\}',
        rendered,
        flags=re.DOTALL,
    )
    assert alt_p_match is not None, f'Expected `bind "Alt p"` block in rendered config.kdl:\n{rendered}'
    alt_p_body = alt_p_match.group(1)
    assert "OverrideLayout" in alt_p_body
    assert 'layout "project"' in alt_p_body
    assert "apply_only_to_active_tab true" in alt_p_body
    assert "retain_existing_terminal_panes false" in alt_p_body

    if shutil.which("zellij") is not None:
        config_file = tmp_path / "config.kdl"
        config_file.write_text(rendered, encoding="utf-8")
        check = subprocess.run(
            ["zellij", "--config", str(config_file), "setup", "--check"],
            capture_output=True,
            text=True,
            check=False,
        )
        assert check.returncode == 0, (
            f"Rendered zellij config is invalid.\nstderr: {check.stderr}\nstdout: {check.stdout}"
        )


@pytest.mark.integration
@pytest.mark.xdist_group("zsh_interactive")
def test_zellij_osc7_precmd_registered(host):
    """Verify _zellij_report_cwd is defined and registered in precmd_functions."""
    result = host.run("zsh -i -l -c 'print ${precmd_functions[@]}'")
    assert result.rc == 0, f"zsh -i -l failed.\nstderr: {result.stderr}"
    assert "_zellij_report_cwd" in result.stdout, f"_zellij_report_cwd not in precmd_functions: {result.stdout!r}"


@pytest.mark.integration
@pytest.mark.xdist_group("zsh_interactive")
def test_zellij_osc7_emits_sequence(host):
    """Verify _zellij_report_cwd emits a valid OSC 7 working-directory sequence."""
    result = host.run("zsh -i -l -c '_zellij_report_cwd'")
    assert result.rc == 0, f"_zellij_report_cwd failed.\nstderr: {result.stderr}"
    assert "\x1b]7;file://" in result.stdout, f"OSC 7 sequence not found in output: {result.stdout!r}"
