"""Replace a tree on disk when its content changed."""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Mapping

from ai_content.tree import ContentError, Entry, read_tree, write_tree

# A specific name, because the output can be a folder of a host.
_STAGING = ".dotfiles-ai-staging"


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


def publish(tree: Mapping[str, Entry], output: Path, path: str, *, dry_run: bool = False) -> bool:
    """Replace ``path`` only when its content differs. Return True when it does. A dry run only compares.

    A run that stops here leaves no folder or a complete one, and the next run converges.
    """
    target, staged = output / path, output / _STAGING / path
    if target.parent.is_symlink():
        raise ContentError(f"{target.parent} is a symlink")
    if _is_current(tree, target):
        return False
    if dry_run:
        return True
    try:
        remove(output / _STAGING)
        write_tree(tree, staged)
        target.parent.mkdir(exist_ok=True)
        remove(target)
        staged.rename(target)
    finally:
        remove(output / _STAGING)
    return True
