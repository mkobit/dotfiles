"""The record of what apply installed, for the items that a host does not show."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Dict, Mapping

from ai_content.migrate import from_version_1
from ai_content.pieces import AGENT_FOLDERS, CURSOR_PLUGINS, SKILL_FOLDERS
from ai_content.tree import ContentError

if TYPE_CHECKING:
    from pathlib import Path

_VERSION = 2
_PATH = ".local/state/dotfiles/ai-content.json"
_FOLDERS = {*AGENT_FOLDERS.values(), *SKILL_FOLDERS.values(), CURSOR_PLUGINS}

# <host>:<plugin> -> digest of the package, <host>:<marketplace> -> path or address of the marketplace,
# and the path of a folder below the home directory -> its host
State = Dict[str, str]


def is_folder(key: str) -> bool:
    return ":" not in key


def checked_path(home: Path, relative: str) -> Path:
    """Return a path below ``home``. Refuse a symlink on the way, because it can point to other content."""
    path = home
    for part in relative.split("/"):
        path = path / part
        if path.is_symlink():
            raise ContentError(f"refusing symlink {path}")
    return path


def load(home: Path) -> State:
    """Return the state. A damaged file stops the run, because an empty state would own nothing."""
    path = checked_path(home, _PATH)
    if not path.exists():
        return {}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        if value["version"] not in (1, _VERSION):
            raise ContentError(f"{path} has version {value['version']!r}, but this tool reads {_VERSION}")
        items = from_version_1(value) if value["version"] == 1 else value["items"]
        state = {str(key): str(item) for key, item in items.items()}
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        raise ContentError(f"{path} is not valid: {error!r}") from error
    for key in filter(is_folder, state):
        # Apply deletes these paths.
        parent, _, name = key.rpartition("/")
        if parent not in _FOLDERS or name in ("", ".", ".."):
            raise ContentError(f"{path} has the unknown folder {key!r}")
    return state


def save(home: Path, state: Mapping[str, str]) -> None:
    path = checked_path(home, _PATH)
    text = json.dumps({"version": _VERSION, "items": state}, indent=2, sort_keys=True) + "\n"
    if path.exists() and path.read_text(encoding="utf-8") == text:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)
