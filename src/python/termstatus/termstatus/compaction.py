"""Reads the auto-compact window that the user configured. Claude Code does not send it to the status line."""

import json
from collections.abc import Mapping
from pathlib import Path

_ENV_VAR = "CLAUDE_CODE_AUTO_COMPACT_WINDOW"


def _positive_int(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


def _from_settings(path: Path, model_id: str | None) -> int | None:
    try:
        settings = json.loads(path.read_text())
    except OSError, ValueError:
        return None
    if not isinstance(settings, dict):
        return None
    models = settings.get("modelSettings")
    model = models.get(model_id.partition("[")[0]) if isinstance(models, dict) and model_id is not None else None
    if isinstance(model, dict) and (window := _positive_int(model.get("autoCompactWindow"))) is not None:
        return window
    return _positive_int(settings.get("autoCompactWindow"))


def configured_window(
    model_id: str | None, project_dir: str | None, *, home: Path, env: Mapping[str, str]
) -> int | None:
    """Returns None when nothing sets the window, so that the status line does not guess the default."""
    override = env.get(_ENV_VAR, "")
    if override.isdecimal() and int(override) > 0:
        return int(override)
    project = [Path(project_dir) / ".claude"] if project_dir is not None else []
    paths = [
        *(directory / name for directory in project for name in ("settings.local.json", "settings.json")),
        home / ".claude" / "settings.json",
    ]
    return next((window for path in paths if (window := _from_settings(path, model_id)) is not None), None)
