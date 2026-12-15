"""Verify host git worktree command policy rendering for Claude Code and Antigravity CLI."""

import json
import shutil
from pathlib import Path

import pytest

from chezmoi_cli import ChezmoiCli

ROOT = Path(__file__).resolve().parents[2]
TEMPLATES = {
    "claude": ROOT / "src/chezmoi/dot_claude/modify_settings.json",
    "antigravity": ROOT / "src/chezmoi/dot_gemini/antigravity-cli/modify_settings.json",
}


def _render_permissions(tool: str) -> dict:
    chezmoi = shutil.which("chezmoi")
    assert chezmoi is not None
    override = {
        "claude_code": {"installation_method": "native", "settings": {}},
        "local": {"bin": {"agy": {"installation_method": "github_releases"}}},
        "gemini": {
            "telemetry": {"enabled": False},
            "general": {"show_feedback_survey": False, "enable_auto_update": False},
            "ui": {"show_line_numbers": True, "show_memory_usage": True},
            "tools": {"sandbox": False, "sandbox_allowed_paths": []},
            "experimental": {"worktrees": False},
        },
    }
    result = (
        ChezmoiCli(executable=chezmoi, config="/dev/null", config_format="toml", source=ROOT)
        .execute_template(file=TEMPLATES[tool], with_stdin=True, override_data=override)
        .run(input="{}", check=True)
    )
    return json.loads(result.stdout)["permissions"]


def _rule(tool: str, head: str) -> str:
    return f"Bash({head}:*)" if tool == "claude" else f"command({head})"


@pytest.mark.parametrize("tool", TEMPLATES)
def test_git_worktree_policy_allows_list_and_prune_only(tool: str) -> None:
    """Allow safe worktree inspection and pruning while keeping add/remove out of allow."""
    allow = set(_render_permissions(tool)["allow"])
    assert _rule(tool, "git worktree list") in allow
    assert _rule(tool, "git worktree prune") in allow
    assert _rule(tool, "git worktree add") not in allow
    assert _rule(tool, "git worktree remove") not in allow
