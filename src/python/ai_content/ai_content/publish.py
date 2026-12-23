"""Replace a tree on disk with two renames, and recover from a run that stopped between them."""

from __future__ import annotations

import contextlib
import fcntl
import os
import shutil
from pathlib import Path
from typing import Generator, Mapping

from ai_content.tree import ContentError, Entry, read_tree, write_tree

# Specific names, because the output can be a folder of a host.
_STAGING = ".dotfiles-ai-staging"
_PREVIOUS = ".dotfiles-ai-previous"


def remove(path: Path) -> None:
    """Delete a working folder. A leftover must not fail a build that is complete."""
    if path.is_symlink() or path.is_file():
        path.unlink()
    if not path.is_dir():
        return
    # A plugin that runs in place can leave read-only folders.
    path.chmod(0o700)
    for current, directories, _ in os.walk(path):
        for name in directories:
            directory = Path(current, name)
            if not directory.is_symlink():
                directory.chmod(0o700)
    shutil.rmtree(path, ignore_errors=True)


def _remove_previous(output: Path, previous: Path) -> None:
    """Delete one saved tree. Keep the others, because each can be the only copy."""
    remove(previous)
    with contextlib.suppress(OSError):
        previous.parent.rmdir()
        (output / _PREVIOUS).rmdir()


def _exists(path: Path) -> bool:
    return path.exists() or path.is_symlink()


def _is_current(tree: Mapping[str, Entry], target: Path) -> bool:
    """Compare a tree with the disk. Bytecode from plugin scripts that ran in place is not a change."""
    if target.is_symlink() or not target.is_dir():
        return False
    try:
        existing = read_tree(target)
    except (ContentError, OSError):
        return False
    return {
        path: entry for path, entry in existing.items() if path in tree or "__pycache__" not in path.split("/")
    } == tree


def recover(output: Path) -> None:
    """Finish or undo a replacement that a previous run did not complete."""
    remove(output / _STAGING)
    for previous in sorted((output / _PREVIOUS).glob("*/*")):
        target = output / previous.relative_to(output / _PREVIOUS)
        if not _exists(target):
            target.parent.mkdir(parents=True, exist_ok=True)
            previous.rename(target)
        _remove_previous(output, previous)


def publish(tree: Mapping[str, Entry], output: Path, path: str) -> bool:
    """Replace ``path`` only when its content differs. Return True after a replacement."""
    target, staged, previous = output / path, output / _STAGING / path, output / _PREVIOUS / path
    if target.parent.is_symlink():
        raise ContentError(f"{target.parent} is a symlink")
    if _is_current(tree, target):
        return False
    try:
        write_tree(tree, staged)
        target.parent.mkdir(exist_ok=True)
        if _exists(target):
            previous.parent.mkdir(parents=True, exist_ok=True)
            target.rename(previous)
        try:
            staged.rename(target)
        except OSError:
            if _exists(previous):
                previous.rename(target)
            raise
    finally:
        remove(output / _STAGING)
    _remove_previous(output, previous)
    return True


@contextlib.contextmanager
def locked(output: Path) -> Generator[None]:
    output.mkdir(parents=True, exist_ok=True)
    with (output / ".lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield
