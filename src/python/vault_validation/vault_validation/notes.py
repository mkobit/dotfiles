"""Check note frontmatter against the vault conventions in the open-format-docs skill."""

import os
import re
from collections.abc import Collection
from datetime import datetime
from pathlib import Path

import yaml

LIFECYCLES = frozenset({"inbox", "active", "evergreen", "archived"})
AUTHORSHIPS = frozenset({"human", "hybrid", "ai"})
OFFSET_TIMESTAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2}", re.ASCII)


def _is_offset_timestamp(value: object) -> bool:
    if not isinstance(value, str) or not OFFSET_TIMESTAMP.fullmatch(value):
        return False
    try:
        datetime.fromisoformat(value)
    except ValueError:
        return False
    return True


def _meta_errors(meta: dict[object, object]) -> list[str]:
    errors: list[str] = []
    kind = meta.get("kind")
    if not isinstance(kind, str) or not kind.strip():
        errors.append("Expected a nonempty meta.kind")
    for key, allowed in (("lifecycle", LIFECYCLES), ("authorship", AUTHORSHIPS)):
        value = meta.get(key)
        if not isinstance(value, str) or value not in allowed:
            errors.append(f"Invalid or missing meta.{key}")

    timestamps = {"meta.created": meta.get("created")}
    if "updated" in meta:
        timestamps["meta.updated"] = meta["updated"]
    for key in ("generated", "verified"):
        section = meta.get(key)
        if isinstance(section, dict) and "at" in section:
            timestamps[f"meta.{key}.at"] = section["at"]
    errors.extend(
        f"Expected YYYY-MM-DDTHH:MM:SS±HH:MM in {name}"
        for name, value in timestamps.items()
        if not _is_offset_timestamp(value)
    )
    return errors


def _note_errors(note: Path) -> list[str]:
    try:
        lines = note.read_text(encoding="utf-8-sig").split("\n")
    except OSError, UnicodeError:
        return ["Could not read the note as UTF-8"]
    if lines[0].strip() != "---":
        return ["Missing YAML frontmatter"]
    end = next((i for i, line in enumerate(lines[1:], 1) if line.strip() in ("---", "...")), None)
    if end is None:
        return ["YAML frontmatter has no closing delimiter"]
    try:
        # BaseLoader keeps each scalar as written, so timestamps are not converted.
        doc = yaml.load("\n".join(lines[1:end]), Loader=yaml.BaseLoader)  # noqa: S506
    except yaml.MarkedYAMLError as exc:
        return [f"Invalid YAML at line {exc.problem_mark.line + 2}" if exc.problem_mark else "Invalid YAML frontmatter"]
    except yaml.YAMLError:
        return ["Invalid YAML frontmatter"]
    meta = doc.get("meta") if isinstance(doc, dict) else None
    return _meta_errors(meta) if isinstance(meta, dict) else ["Expected a meta mapping"]


def check_notes(vault: Path, skip_root_folders: Collection[str]) -> dict[str, object]:
    """Return a report with no run time, so that the same findings give the same content."""
    checked = 0
    errors: list[dict[str, str]] = []

    def scan_error(error: OSError) -> None:
        folder = Path(error.filename).relative_to(vault).as_posix()
        errors.append({"path": folder, "message": "Could not scan the folder"})

    for directory, folders, files in os.walk(vault, onerror=scan_error):
        # Folders with a "_" prefix hold staging copies, not maintained notes.
        folders[:] = sorted(
            name
            for name in folders
            if not name.startswith((".", "_")) and not (Path(directory) == vault and name in skip_root_folders)
        )
        for name in sorted(files):
            note = Path(directory) / name
            if note.suffix.lower() != ".md" or name.startswith(".") or note.is_symlink():
                continue
            checked += 1
            path = note.relative_to(vault).as_posix()
            errors.extend({"path": path, "message": message} for message in _note_errors(note))

    status = "needs-attention" if errors else "ok"
    return {"version": 1, "status": status, "files_checked": checked, "errors": errors}
