"""Compare each archive with its committed lock, or write the lock for a review."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any, Callable, Mapping

from ai_content.archive import read_archive
from ai_content.catalog import parse_sources
from ai_content.inventory import agent_items, take_inventory
from ai_content.pieces import selected_content
from ai_content.tree import ContentError

if TYPE_CHECKING:
    from pathlib import Path

    from ai_content.catalog import Source
    from ai_content.tree import Entry, Tree

_SHOWN = 10


def _lock(source: Source, tree: Mapping[str, Entry]) -> Mapping[str, Any]:
    if source.kind == "agents":
        items = agent_items(selected_content(source, tree))
    else:
        items = take_inventory(tree if source.kind == "plugins" else selected_content(source, tree))
    return {"archive_sha256": source.sha256, "items": items}


def _path(locks: Path, source: Source) -> Path:
    return locks / f"{source.name}.json"


def _differences(locked: Mapping[str, Any], actual: Mapping[str, Any]) -> list[str]:
    return [
        f"{'added' if key not in locked else 'removed' if key not in actual else 'changed'} {key}"
        for key in sorted({*locked, *actual})
        if locked.get(key) != actual.get(key)
    ]


def check_lock(source: Source, tree: Mapping[str, Entry], locks: Path) -> None:
    """Reject an archive that a person did not approve in the lock."""
    actual = _lock(source, tree)
    path = _path(locks, source)
    try:
        locked = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise ContentError(f"no lock at {path}. Review the source, then write its lock") from error
    except (OSError, ValueError) as error:
        raise ContentError(f"cannot read lock {path}: {error}") from error
    if locked == actual:
        return
    if not isinstance(locked, dict) or not isinstance(locked.get("items"), dict):
        raise ContentError(f"lock {path} is not valid")
    changes = _differences(locked["items"], actual["items"])
    if locked.get("archive_sha256") != source.sha256:
        changes.insert(0, "changed archive_sha256")
    more = f", and {len(changes) - _SHOWN} more" if len(changes) > _SHOWN else ""
    raise ContentError(
        f"the source does not match its lock: {', '.join(changes[:_SHOWN]) or 'unknown lock keys'}{more}"
    )


def read_locked_archive(source: Source, archives: Path, locks: Path) -> Tree:
    tree = read_archive(archives / f"{source.name}.tar.gz", source.sha256)
    check_lock(source, tree, locks)
    return tree


def _for_each(catalog: object, action: Callable[[Source], object]) -> dict[str, str]:
    """Run an action for each declared source, also for one that this machine does not install."""
    sources, errors = parse_sources(catalog)
    for source in sources:
        try:
            action(source)
        except (ContentError, OSError, RecursionError) as error:  # noqa: PERF203 - report each source
            errors[source.name] = str(error)
    return errors


def write_locks(catalog: object, archives: Path, locks: Path) -> Mapping[str, str]:
    def write(source: Source) -> None:
        lock = _lock(source, read_archive(archives / f"{source.name}.tar.gz", source.sha256))
        locks.mkdir(parents=True, exist_ok=True)
        text = json.dumps(lock, indent=2, sort_keys=True, ensure_ascii=True) + "\n"
        _path(locks, source).write_text(text, encoding="utf-8")

    return _for_each(catalog, write)


def check_locks(catalog: object, archives: Path, locks: Path) -> Mapping[str, str]:
    errors = _for_each(catalog, lambda source: read_locked_archive(source, archives, locks))
    sources, invalid = parse_sources(catalog)
    declared = {source.name for source in sources} | set(invalid)
    return {
        **errors,
        **{path.stem: f"lock {path} has no source" for path in locks.glob("*.json") if path.stem not in declared},
    }
