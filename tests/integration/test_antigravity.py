import json
import subprocess
import tomllib
from pathlib import Path
from typing import Any

import pytest

from chezmoi_cli import ChezmoiCli


@pytest.mark.integration
@pytest.mark.chezmoi_installation("local.bin.agy", methods={"github_releases", "preinstalled"})
def test_antigravity_version(host):
    """Verify that the agy CLI is operational when enabled."""
    result = host.run("agy --version")
    assert result.rc == 0, f"'agy --version' failed.\nstderr: {result.stderr}\nstdout: {result.stdout}"


@pytest.mark.integration
def test_antigravity_settings_deployed(host, chezmoi_dest):
    """Verify ~/.gemini/antigravity-cli/settings.json exists after chezmoi apply."""
    settings_file = host.file(str(chezmoi_dest / ".gemini" / "antigravity-cli" / "settings.json"))
    assert settings_file.exists, "~/.gemini/antigravity-cli/settings.json does not exist"


def _deep_merge(target: dict[str, Any], source: dict[str, Any]) -> dict[str, Any]:
    for key, value in source.items():
        if key in target and isinstance(target[key], dict) and isinstance(value, dict):
            _deep_merge(target[key], value)
        else:
            target[key] = value
    return target


def _render_antigravity_settings(
    stdin: str,
    agy_method: str,
    override_data: dict[str, Any] | None = None,
) -> subprocess.CompletedProcess[str]:
    template = Path.cwd() / "src/chezmoi/dot_gemini/antigravity-cli/modify_settings.json"
    data: dict[str, Any] = {"local": {"bin": {"agy": {"installation_method": agy_method}}}}
    if override_data is not None:
        _deep_merge(data, override_data)
    return (
        ChezmoiCli(config="/dev/null", config_format="toml", source=Path.cwd())
        .execute_template(file=template, with_stdin=True, override_data=data)
        .run(input=stdin)
    )


@pytest.mark.integration
def test_antigravity_statusline_template_is_configured() -> None:
    result = _render_antigravity_settings(
        '{"title":"stale","statusLine":{"type":"command","command":"stale","enabled":false}}',
        "preinstalled",
    )
    assert result.returncode == 0, result.stderr
    rendered = json.loads(result.stdout)
    assert rendered["statusLine"] == {
        "type": "command",
        "command": "statusline antigravity render",
        "enabled": True,
    }
    assert "title" not in rendered


@pytest.mark.integration
def test_antigravity_statusline_template_removes_stale_settings_when_disabled() -> None:
    result = _render_antigravity_settings(
        '{"title":"stale","statusLine":{"type":"command","command":"stale","enabled":false}}',
        "none",
    )
    assert result.returncode == 0, result.stderr
    rendered = json.loads(result.stdout)
    assert "statusLine" not in rendered
    assert "title" not in rendered


@pytest.mark.integration
def test_legacy_gemini_settings_removed(host, chezmoi_dest):
    """Verify ~/.gemini/settings.json does not exist after chezmoi apply."""
    legacy_file = host.file(str(chezmoi_dest / ".gemini" / "settings.json"))
    assert not legacy_file.exists, "~/.gemini/settings.json still exists"


@pytest.mark.integration
def test_antigravity_show_feedback_survey_disabled() -> None:
    result = _render_antigravity_settings("{}", "preinstalled")
    assert result.returncode == 0, result.stderr
    rendered = json.loads(result.stdout)
    assert rendered.get("showFeedbackSurvey") is False
    assert "showFeedbackSurvey" not in rendered.get("general", {})


@pytest.mark.integration
def test_antigravity_vim_mode_settings() -> None:
    result = _render_antigravity_settings("{}", "preinstalled")
    assert result.returncode == 0, result.stderr
    rendered = json.loads(result.stdout)
    assert rendered.get("editorMode") == "vim"
    assert rendered.get("vimInsertFirst") is True


@pytest.mark.integration
def test_antigravity_agent_mode_default() -> None:
    result = _render_antigravity_settings("{}", "preinstalled")
    assert result.returncode == 0, result.stderr
    rendered = json.loads(result.stdout)
    assert rendered.get("agentMode") == "accept-edits"


@pytest.mark.integration
def test_antigravity_permissions_merges_live_and_configured_urls() -> None:
    result = _render_antigravity_settings(
        '{"permissions":{"allow":["read_url(example.com)"]}}',
        "preinstalled",
    )
    assert result.returncode == 0, result.stderr
    rendered = json.loads(result.stdout)
    allow = rendered.get("permissions", {}).get("allow", [])
    assert "read_url(example.com)" in allow
    assert "read_url(antigravity.google)" in allow


def _render_antigravity_keybindings(
    stdin: str = "",
    override_data: dict[str, Any] | None = None,
) -> subprocess.CompletedProcess[str]:
    template = Path.cwd() / "src/chezmoi/dot_gemini/antigravity-cli/modify_keybindings.json"
    return (
        ChezmoiCli(config="/dev/null", config_format="toml", source=Path.cwd())
        .execute_template(file=template, with_stdin=True, override_data=override_data)
        .run(input=stdin)
    )


@pytest.mark.integration
def test_antigravity_keybindings_renders_configured_mappings() -> None:
    result = _render_antigravity_keybindings()
    assert result.returncode == 0, result.stderr
    rendered = json.loads(result.stdout)
    assert rendered["vim.insert.insert_newline"] == ["alt+enter", "ctrl+j", "shift+enter"]
    assert rendered["vim.insert.submit"] == ["ctrl+enter", "ctrl+s", "enter"]


@pytest.mark.integration
def test_antigravity_keybindings_empty_when_no_keybindings_configured() -> None:
    result = _render_antigravity_keybindings(override_data={"gemini": {"keybindings": None}})
    assert result.returncode == 0, result.stderr
    assert result.stdout == ""


@pytest.mark.integration
def test_antigravity_keybindings_upserts_and_preserves_existing_keys() -> None:
    initial = {
        "edit.yank": ["ctrl+y"],
        "vim.insert.submit": ["alt+s"],
    }
    result = _render_antigravity_keybindings(stdin=json.dumps(initial))
    assert result.returncode == 0, result.stderr
    rendered = json.loads(result.stdout)
    assert rendered["edit.yank"] == ["ctrl+y"]
    assert rendered["vim.insert.insert_newline"] == ["alt+enter", "ctrl+j", "shift+enter"]
    assert rendered["vim.insert.submit"] == ["ctrl+enter", "ctrl+s", "enter"]


@pytest.mark.integration
def test_antigravity_keybindings_preserves_exact_stdin_when_matching() -> None:
    initial = '{\n  "custom.action": ["ctrl+k"],\n  "vim.insert.insert_newline": ["alt+enter", "ctrl+j", "shift+enter"],\n  "vim.insert.submit": ["ctrl+enter", "ctrl+s", "enter"]\n}\n'
    result = _render_antigravity_keybindings(stdin=initial)
    assert result.returncode == 0, result.stderr
    assert result.stdout == initial


@pytest.mark.integration
def test_antigravity_keybindings_matches_regardless_of_shortcut_list_order() -> None:
    initial = '{\n  "vim.insert.insert_newline": ["ctrl+j", "alt+enter", "shift+enter"],\n  "vim.insert.submit": ["enter", "ctrl+s", "ctrl+enter"]\n}\n'
    result = _render_antigravity_keybindings(stdin=initial)
    assert result.returncode == 0, result.stderr
    assert result.stdout == initial


@pytest.mark.integration
def test_antigravity_keybindings_updates_when_chord_modifiers_differ() -> None:
    initial = '{\n  "vim.insert.insert_newline": ["alt+enter", "ctrl+j", "shift+enter"],\n  "vim.insert.submit": ["enter+ctrl", "ctrl+s", "enter"]\n}\n'
    result = _render_antigravity_keybindings(stdin=initial)
    assert result.returncode == 0, result.stderr
    assert result.stdout != initial
    rendered = json.loads(result.stdout)
    assert rendered["vim.insert.submit"] == ["ctrl+enter", "ctrl+s", "enter"]


@pytest.mark.integration
def test_antigravity_keybindings_deletes_key_via_remove_list() -> None:
    initial = json.dumps(
        {
            "to.delete": ["ctrl+d"],
            "vim.insert.insert_newline": ["alt+enter", "ctrl+j", "shift+enter"],
            "vim.insert.submit": ["ctrl+enter", "ctrl+s", "enter"],
        }
    )
    result = _render_antigravity_keybindings(
        stdin=initial,
        override_data={"gemini": {"keybindings_remove": ["to.delete"]}},
    )
    assert result.returncode == 0, result.stderr
    rendered = json.loads(result.stdout)
    assert "to.delete" not in rendered


@pytest.mark.integration
def test_antigravity_keybindings_deletes_key_via_boolean_false() -> None:
    initial = json.dumps(
        {
            "to.delete": ["ctrl+d"],
            "vim.insert.insert_newline": ["alt+enter", "ctrl+j", "shift+enter"],
            "vim.insert.submit": ["ctrl+enter", "ctrl+s", "enter"],
        }
    )
    result = _render_antigravity_keybindings(
        stdin=initial,
        override_data={"gemini": {"keybindings": {"to.delete": False}}},
    )
    assert result.returncode == 0, result.stderr
    rendered = json.loads(result.stdout)
    assert "to.delete" not in rendered


def _render_antigravity_externals(template_name: str, agy_method: str) -> dict[str, Any]:
    template = Path.cwd() / "src/chezmoi/.chezmoiexternals" / template_name
    result = (
        ChezmoiCli(config="/dev/null", config_format="toml", source=Path.cwd())
        .execute_template(
            file=template,
            override_data={"local": {"bin": {"agy": {"installation_method": agy_method}}}},
        )
        .run()
    )
    assert result.returncode == 0, result.stderr
    return tomllib.loads(result.stdout)


@pytest.mark.integration
def test_antigravity_skills_are_not_copied_globally() -> None:
    enabled = _render_antigravity_externals("ai-skills.toml.tmpl", "preinstalled")
    disabled = _render_antigravity_externals("ai-skills.toml.tmpl", "none")
    antigravity_prefix = ".gemini/antigravity-cli/skills/"
    assert not any(path.startswith(antigravity_prefix) for path in enabled)
    assert enabled == disabled


@pytest.mark.integration
def test_antigravity_externals_are_omitted_when_agy_is_disabled() -> None:
    enabled = _render_antigravity_externals("ai-agents.toml.tmpl", "preinstalled")
    disabled = _render_antigravity_externals("ai-agents.toml.tmpl", "none")
    antigravity_prefix = ".gemini/antigravity-cli/skills/"
    assert any(path.startswith(antigravity_prefix) for path in enabled)
    assert not any(path.startswith(antigravity_prefix) for path in disabled)
    assert {path: entry for path, entry in disabled.items() if not path.startswith(antigravity_prefix)} == {
        path: entry for path, entry in enabled.items() if not path.startswith(antigravity_prefix)
    }


@pytest.mark.integration
def test_antigravity_auto_update_disabled_in_shell_configs() -> None:
    for shell_file in [
        "dot_dotfiles/bash/config.bash.tmpl",
        "dot_dotfiles/zsh/config.zsh.tmpl",
        "modify_dot_zshenv.tmpl",
        "modify_dot_zprofile.tmpl",
        "modify_dot_bash_profile.tmpl",
        "dot_config/environment.d/10-default-env.conf.tmpl",
    ]:
        template = Path.cwd() / "src/chezmoi" / shell_file
        result = (
            ChezmoiCli(config="/dev/null", config_format="toml", source=Path.cwd())
            .execute_template(file=template)
            .run()
        )
        assert result.returncode == 0, result.stderr
        assert "AGY_CLI_DISABLE_AUTO_UPDATE=true" in result.stdout


@pytest.mark.integration
def test_zshenv_modify_script_preserves_existing_lines_and_is_idempotent() -> None:
    template = Path.cwd() / "src/chezmoi/modify_dot_zshenv.tmpl"
    rendered = (
        ChezmoiCli(config="/dev/null", config_format="toml", source=Path.cwd()).execute_template(file=template).run()
    )
    assert rendered.returncode == 0, rendered.stderr

    initial = 'export CUSTOM_VAR="keep"\n'
    first = subprocess.run(["sh", "-c", rendered.stdout], input=initial, capture_output=True, text=True, check=False)
    assert first.returncode == 0, first.stderr
    assert 'export CUSTOM_VAR="keep"' in first.stdout
    assert "export AGY_CLI_DISABLE_AUTO_UPDATE=true" in first.stdout

    second = subprocess.run(
        ["sh", "-c", rendered.stdout], input=first.stdout, capture_output=True, text=True, check=False
    )
    assert second.returncode == 0, second.stderr
    assert second.stdout == first.stdout


@pytest.mark.integration
def test_antigravity_settings_prunes_dead_gemini_cli_keys_and_preserves_valid_keys() -> None:
    live = json.dumps(
        {
            "model": "Gemini 4 Neon",
            "allowNonWorkspaceAccess": True,
            "trustedWorkspaces": ["/tmp/example"],
            "enableTelemetry": False,
            "telemetry": {"enabled": False},
            "ui": {"showLineNumbers": True},
            "general": {"enableAutoUpdate": False, "previewFeatures": True},
            "security": {"auth": {"selectedType": "oauth-personal"}},
            "tools": {"sandbox": False},
            "context": {"includeDirectories": ["~/.config/gh"]},
            "experimental": {"worktrees": True},
        }
    )
    result = _render_antigravity_settings(live, "preinstalled")
    assert result.returncode == 0, result.stderr
    rendered = json.loads(result.stdout)

    for dead_key in (
        "context",
        "enableTelemetry",
        "experimental",
        "general",
        "security",
        "telemetry",
        "tools",
        "ui",
    ):
        assert dead_key not in rendered, f"Dead Gemini CLI key {dead_key!r} should be pruned"

    assert rendered["model"] == "Gemini 4 Neon"
    assert rendered["allowNonWorkspaceAccess"] is True
    assert rendered["trustedWorkspaces"] == ["/tmp/example"]
    assert rendered["agentMode"] == "accept-edits"
    assert rendered["showFeedbackSurvey"] is False
    assert rendered["editorMode"] == "vim"
    assert rendered["vimInsertFirst"] is True


@pytest.mark.integration
def test_agy_update_is_denied_in_agent_command_policy() -> None:
    ag_result = _render_antigravity_settings("{}", "preinstalled")
    assert ag_result.returncode == 0, ag_result.stderr
    ag_deny = json.loads(ag_result.stdout)["permissions"]["deny"]
    assert "command(agy update)" in ag_deny

    claude_template = Path.cwd() / "src/chezmoi/dot_claude/modify_settings.json"
    claude_result = (
        ChezmoiCli(config="/dev/null", config_format="toml", source=Path.cwd())
        .execute_template(
            file=claude_template,
            with_stdin=True,
            override_data={"claude_code": {"installation_method": "native", "settings": {}}},
        )
        .run(input="{}")
    )
    assert claude_result.returncode == 0, claude_result.stderr
    claude_deny = json.loads(claude_result.stdout)["permissions"]["deny"]
    assert "Bash(agy update:*)" in claude_deny
