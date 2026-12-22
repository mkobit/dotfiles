import json
from pathlib import Path

import pytest

from termstatus.compaction import configured_window


def _write(directory: Path, name: str, settings: object) -> None:
    (directory / ".claude").mkdir(parents=True, exist_ok=True)
    (directory / ".claude" / name).write_text(json.dumps(settings))


def test_unset_window_is_unknown(tmp_path: Path) -> None:
    _write(tmp_path, "settings.json", {"autoCompactWindow": None})
    assert configured_window("claude-opus-5-6", None, home=tmp_path, env={}) is None


@pytest.mark.parametrize(
    ("env", "model_id", "expected"),
    [
        ({"CLAUDE_CODE_AUTO_COMPACT_WINDOW": "200000"}, "claude-opus-5-6", 200_000),
        ({}, "claude-opus-5-6[1m]", 600_000),
        ({}, "claude-other", 500_000),
    ],
)
def test_user_setting_precedence(tmp_path: Path, env: dict[str, str], model_id: str, expected: int) -> None:
    models = {"claude-opus-5-6": {"autoCompactWindow": 600_000}}
    _write(tmp_path, "settings.json", {"autoCompactWindow": 500_000, "modelSettings": models})
    assert configured_window(model_id, None, home=tmp_path, env=env) == expected


def test_project_setting_overrides_user_setting(tmp_path: Path) -> None:
    project = tmp_path / "project"
    _write(tmp_path, "settings.json", {"autoCompactWindow": 500_000})
    _write(project, "settings.json", {"autoCompactWindow": 300_000})
    assert configured_window(None, str(project), home=tmp_path, env={}) == 300_000
