"""Settings modify templates keep the live text when only its formatting differs."""

import json
from pathlib import Path
from typing import Any

import pytest

from chezmoi_cli import ChezmoiCli

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src/chezmoi"
TEMPLATES = {
    "claude": ("dot_claude/modify_settings.json", {}),
    "antigravity": (
        "dot_gemini/antigravity-cli/modify_settings.json",
        {"local": {"bin": {"agy": {"installation_method": "preinstalled"}}}},
    ),
    "antigravity-disabled": (
        "dot_gemini/antigravity-cli/modify_settings.json",
        {"local": {"bin": {"agy": {"installation_method": "none"}}}},
    ),
    "pi": ("dot_pi/agent/modify_settings.json", {}),
}
# A value that each template changes, so that the live file must be rewritten.
STALE = {
    "claude": {"permissions": {"tools": ["stale"]}},
    "antigravity": {"title": "stale"},
    "antigravity-disabled": {"title": "stale"},
    "pi": {"enableAnalytics": True},
}


def _render(name: str, stdin: str, destination: Path) -> str:
    template, data = TEMPLATES[name]
    result = (
        ChezmoiCli(config="/dev/null", config_format="toml", source=SOURCE_ROOT.parents[1], destination=destination)
        .execute_template(file=SOURCE_ROOT / template, with_stdin=True, override_data=data)
        .run(input=stdin)
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


def _reverse_keys(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _reverse_keys(value[key]) for key in reversed(value)}
    if isinstance(value, list):
        return [_reverse_keys(item) for item in value]
    return value


def _managed_settings(name: str, destination: Path) -> dict[str, Any]:
    return json.loads(_render(name, '{"zCustom":{"b":1,"a":null}}', destination))


@pytest.mark.integration
@pytest.mark.parametrize("name", TEMPLATES)
def test_equal_settings_keep_live_text(name, tmp_path):
    body = json.dumps(_reverse_keys(_managed_settings(name, tmp_path)), indent=4)
    numbers = '"zNumbers": [1.0, 1e3, 9007199254740993, 123456789012345678901234567890, 0.10]'
    live = "{" + numbers + "," + body.removeprefix("{") + "\n\n"

    assert _render(name, live, tmp_path) == live


@pytest.mark.integration
@pytest.mark.parametrize("name", TEMPLATES)
def test_different_settings_are_rewritten(name, tmp_path):
    expected = _managed_settings(name, tmp_path)
    stale = _reverse_keys(expected)
    for key, value in STALE[name].items():
        stale[key] = {**stale.get(key, {}), **value} if isinstance(value, dict) else value

    assert json.loads(_render(name, json.dumps(stale), tmp_path)) == expected


@pytest.mark.integration
@pytest.mark.parametrize("name", TEMPLATES)
def test_empty_input_renders_settings(name, tmp_path):
    assert isinstance(json.loads(_render(name, "", tmp_path)), dict)
