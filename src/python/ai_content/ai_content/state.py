"""The record of each item that the installer delivered, in one JSON file."""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
from pathlib import Path
from typing import Any, Generator, Mapping, NamedTuple

from ai_content.pieces import AGENT_FOLDERS, SKILL_FOLDERS
from ai_content.tree import ContentError

_VERSION = 1
_FOLDER = ".local/state/dotfiles"
_FILE = "ai-content.json"
_FOLDERS = {*AGENT_FOLDERS.values(), *SKILL_FOLDERS.values()}


class Item(NamedTuple):
    """A plugin of a marketplace, or the marketplace when ``plugin`` is empty."""

    host: str
    marketplace: str
    plugin: str = ""

    @property
    def id(self) -> str:
        return f"{self.plugin}@{self.marketplace}" if self.plugin else self.marketplace


def checked_path(home: Path, relative: str) -> Path:
    """Return a path below ``home``. Refuse a symlink on the way, because it can point to other content."""
    path = home
    for part in relative.split("/"):
        path = path / part
        if path.is_symlink():
            raise ContentError(f"refusing symlink {path}")
    return path


class State:
    """Save after each change, so a later failure does not lose what is already installed."""

    def __init__(self, home: Path, *, read_only: bool = False) -> None:
        self.path = checked_path(home, f"{_FOLDER}/{_FILE}")
        self._read_only = read_only
        self.items: dict[Item, Mapping[str, Any]] = {}
        # <host>/<marketplace> -> source that built the tree
        self.trees: dict[str, str] = {}
        # path below the home directory -> record of a direct skill or an agent folder
        self.folders: dict[str, Mapping[str, Any]] = {}
        self._text = self.path.read_text(encoding="utf-8") if self.path.exists() else None
        if self._text is not None:
            self._parse(self._text)

    def _parse(self, text: str) -> None:
        # A damaged file must stop the run. An empty state would look like a machine that owns nothing.
        try:
            value = json.loads(text)
            if value["version"] != _VERSION:
                raise ContentError(f"{self.path} has version {value['version']!r}, but this tool reads {_VERSION}")
            self.trees = {str(path): str(source) for path, source in value["trees"].items()}
            for path, record in value.get("folders", {}).items():
                # The installer deletes these paths.
                if path.rpartition("/")[0] not in _FOLDERS or path.rpartition("/")[2] in ("", ".", ".."):
                    raise ContentError(f"{self.path} has the unknown folder {path!r}")
                self.folders[path] = dict(record)
            for record in value["items"]:
                item = Item(record.pop("host"), record.pop("marketplace"), record.pop("plugin", ""))
                self.items[item] = record
        except (AttributeError, KeyError, TypeError, ValueError) as error:
            raise ContentError(f"{self.path} is not valid: {error!r}") from error

    @property
    def exists(self) -> bool:
        return self._text is not None

    def owns(self, item: Item) -> bool:
        return item in self.items

    def claim(self, item: Item, **fields: Any) -> None:
        self.items[item] = fields
        self.save()

    def drop(self, item: Item) -> None:
        if self.items.pop(item, None) is not None:
            self.save()

    def save(self) -> None:
        records = [
            {"host": item.host, "marketplace": item.marketplace, "plugin": item.plugin, **fields}
            for item, fields in sorted(self.items.items(), key=lambda pair: pair[0])
        ]
        value = {"version": _VERSION, "items": records, "trees": self.trees, "folders": self.folders}
        text = json.dumps(value, indent=2, sort_keys=True) + "\n"
        if self._read_only or text == self._text:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(f".{self.path.name}.{os.getpid()}.tmp")
        try:
            temporary.write_text(text, encoding="utf-8")
            temporary.replace(self.path)
        finally:
            if temporary.exists():
                temporary.unlink()
        self._text = text


@contextlib.contextmanager
def state_lock(home: Path) -> Generator[None]:
    """Let one installer run at a time."""
    folder = checked_path(home, _FOLDER)
    folder.mkdir(parents=True, exist_ok=True)
    with checked_path(home, f"{_FOLDER}/.{_FILE}.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield
