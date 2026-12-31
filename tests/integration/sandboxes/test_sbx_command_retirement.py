"""Check SBX permission migration through real chezmoi templates."""

import json
import shutil
import tomllib
from pathlib import Path

import pytest

from chezmoi_cli import ChezmoiCli

ROOT = Path(__file__).resolve().parents[3]
SBX_POLICY_DATA = ROOT / "src/chezmoi/.chezmoidata/ai/command_policy/sbx.toml"
TEMPLATES = {
    "claude": ROOT / "src/chezmoi/dot_claude/modify_settings.json",
    "antigravity": ROOT / "src/chezmoi/dot_gemini/antigravity-cli/modify_settings.json",
}
RETIRED_HEADS = (
    "sbx kit",
    "sbx env exec",
    "sbx kit pack",
    "sbx --help",
    "sbx help",
    "sbx ls",
    "sbx list",
    "sbx version",
)
OLD = {
    "claude": tuple(f"Bash({head}:*)" for head in RETIRED_HEADS),
    "antigravity": tuple(f"command({head})" for head in RETIRED_HEADS),
}
RETIRED_OVERRIDE = {"ai": {"command_policy": {"retired_commands": dict.fromkeys(RETIRED_HEADS, True)}}}
KEEP = {
    "claude": ("Bash(sbx env exec .sbx/sbxenv.yaml:*)", "Bash(sbx custom:*)", "Read(./notes.md)"),
    "antigravity": (
        "command(sbx env exec .sbx/sbxenv.yaml)",
        "command(sbx custom)",
        "read_url(example.com)",
    ),
}


ALLOW_HEADS = {
    "sbx --version",
    "sbx version",
    "sbx --help",
    "sbx help",
    "sbx ls",
    "sbx list",
    "sbx inspect",
    "sbx daemon status",
    "sbx env plan",
    "sbx kit inspect",
    "sbx kit validate",
    "sbx kit verify",
    "sbx kit provenance",
    "sbx policy check",
    "sbx policy inspect",
    "sbx policy log",
    "sbx policy ls",
    "sbx mcp inspect",
    "sbx mcp ls",
    "sbx skills ls",
    "sbx template inspect",
    "sbx template ls",
    "sbx settings get",
    "sbx settings ls",
    "sbx create",
    "sbx env create",
    "sbx env exec",
    "sbx rm",
    "sbx env rm",
}
PROMPT_HEADS = {"sbx run", "sbx env run", "sbx exec"}


def rule(tool: str, head: str) -> str:
    return f"Bash({head}:*)" if tool == "claude" else f"command({head})"


def _render(tool: str, live: dict | None = None, override: dict | None = None, source: Path = ROOT) -> dict:
    data = {"local": {"bin": {"agy": {"installation_method": "preinstalled"}}}}
    if override:
        data.update(override)
    result = (
        ChezmoiCli(config="/dev/null", config_format="toml", source=source)
        .execute_template(
            file=source / TEMPLATES[tool].relative_to(ROOT),
            with_stdin=True,
            override_data=data,
        )
        .run(input=json.dumps(live or {}))
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


@pytest.mark.parametrize("tool", TEMPLATES)
def test_fresh_settings_grant_selected_sbx_heads(tool: str) -> None:
    allow = _render(tool)["permissions"]["allow"]
    actual = {entry for entry in allow if entry.startswith(("Bash(sbx ", "command(sbx "))}
    assert actual == {rule(tool, head) for head in ALLOW_HEADS}


def test_sbx_policy_catalog_has_no_retired_commands() -> None:
    """Keep overdue retired command entries out of the default SBX catalog."""
    with SBX_POLICY_DATA.open("rb") as catalog_file:
        catalog = tomllib.load(catalog_file)
    assert "retired_commands" not in catalog["ai"]["command_policy"]


@pytest.mark.parametrize("tool", TEMPLATES)
def test_retirement_removes_exact_live_grants_only(tool: str) -> None:
    live = {"permissions": {"allow": [*OLD[tool], *KEEP[tool]], "unknown": 7}, "custom": True}
    rendered = _render(tool, live, RETIRED_OVERRIDE)
    allow = rendered["permissions"]["allow"]
    approved = {rule(tool, head) for head in ALLOW_HEADS}
    assert all(entry not in allow for entry in OLD[tool] if entry not in approved)
    assert all(entry in allow for entry in KEEP[tool])
    assert rendered["permissions"]["unknown"] == 7
    assert rendered["custom"] is True


@pytest.mark.parametrize("tool", TEMPLATES)
@pytest.mark.parametrize("head", ["sbx kit pack", "sbx list"])
def test_overlay_command_grant_survives_retirement(tool: str, head: str) -> None:
    entry = f"Bash({head}:*)" if tool == "claude" else f"command({head})"
    override = {
        "ai": {
            "command_policy": {
                "commands": {head: "allow"},
                "retired_commands": {head: True},
            }
        }
    }
    allow = _render(tool, {"permissions": {"allow": [entry]}}, override)["permissions"]["allow"]
    assert entry in allow


@pytest.mark.parametrize("tool", TEMPLATES)
def test_configured_ensure_survives_retirement(tool: str) -> None:
    entry = rule(tool, "sbx kit pack")
    override: dict = {"ai": {"command_policy": {"retired_commands": {"sbx kit pack": True}}}}
    if tool == "claude":
        override["claude_code"] = {"settings": {"permissions": {"allow": [entry]}}}
    else:
        override["gemini"] = {"permissions": {"allow": [entry]}}
    allow = _render(tool, {"permissions": {"allow": [entry]}}, override)["permissions"]["allow"]
    assert entry in allow


@pytest.mark.parametrize("tool", TEMPLATES)
def test_explicit_removal_wins_over_computed_ensure_and_live(tool: str) -> None:
    entry = OLD[tool][1]
    override: dict = {
        "ai": {
            "command_policy": {
                "commands": {"sbx env exec": "allow"},
                "retired_commands": {"sbx env exec": True},
            }
        }
    }
    if tool == "claude":
        override["claude_code"] = {"settings": {"permissions": {"allow": [entry], "remove": [entry]}}}
    else:
        override["gemini"] = {"permissions": {"allow": [entry], "remove": [entry]}}
    allow = _render(tool, {"permissions": {"allow": [entry]}}, override)["permissions"]["allow"]
    assert entry not in allow


@pytest.mark.parametrize("tool", TEMPLATES)
def test_allowed_command_replaces_a_live_prompt(tool: str) -> None:
    """An earlier apply left an ask rule, which wins over allow in both tools."""
    changed, custom = rule(tool, "sbx env exec"), rule(tool, "custom ask")
    permissions = _render(tool, {"permissions": {"ask": [changed, custom]}})["permissions"]
    assert changed in permissions["allow"]
    assert changed not in permissions["ask"]
    assert custom in permissions["ask"]


@pytest.mark.parametrize("tool", TEMPLATES)
def test_retirement_render_is_idempotent(tool: str) -> None:
    live = {"permissions": {"allow": [OLD[tool][0], KEEP[tool][0]]}, "custom": True}
    first = _render(tool, live, RETIRED_OVERRIDE)
    assert _render(tool, first, RETIRED_OVERRIDE) == first


def test_disabled_antigravity_path_keeps_live_permissions() -> None:
    override = {"local": {"bin": {"agy": {"installation_method": "none"}}}}
    live = {"permissions": {"allow": [OLD["antigravity"][0]]}}
    assert _render("antigravity", live, override) == live


@pytest.mark.parametrize("tool", TEMPLATES)
def test_false_retirement_flag_keeps_live_grant(tool: str) -> None:
    override = {"ai": {"command_policy": {"retired_commands": {"sbx env exec": False}}}}
    allow = _render(tool, {"permissions": {"allow": [OLD[tool][1]]}}, override)["permissions"]["allow"]
    assert OLD[tool][1] in allow


@pytest.mark.parametrize("tool", TEMPLATES)
def test_missing_retirement_data_is_safe(tool: str, tmp_path: Path) -> None:
    source = tmp_path / "checkout"
    shutil.copytree(ROOT / "src/chezmoi", source / "src/chezmoi")
    (source / "src/chezmoi/.chezmoidata/ai/command_policy/sbx.toml").unlink()
    live = {"permissions": {"allow": [OLD[tool][1]]}}
    assert OLD[tool][1] in _render(tool, live, source=source)["permissions"]["allow"]
