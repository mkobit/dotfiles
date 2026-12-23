"""An in-memory file tree with one canonical form, digest, and on-disk layout."""

from __future__ import annotations

import hashlib
import json
import os
import posixpath
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Mapping, Union

_MAX_LINKS = 40


class ContentError(Exception):
    """Raised when declared or downloaded content is not valid."""


@dataclass(frozen=True)
class File:
    data: bytes
    executable: bool = False


@dataclass(frozen=True)
class Link:
    target: str


@dataclass(frozen=True)
class Directory:
    pass


Entry = Union[File, Link, Directory]
# Keys are normalized POSIX paths relative to the root. The root itself is not a key.
Tree = Dict[str, Entry]


def resolve(tree: Mapping[str, Entry], path: str) -> str:
    """Follow links as the operating system does and return the real path, "." for the root.

    A lexical check is not sufficient: ".." after a link goes to the parent of the link target.
    """
    pending = path.split("/")[::-1]
    real: list[str] = []
    links = 0
    while pending:
        part = pending.pop()
        if part in ("", "."):
            continue
        if part == "..":
            if not real:
                raise ContentError(f"path {path!r} leaves the package")
            # On a case-insensitive file system, a name that is absent here can still match a link.
            if "/".join(real) not in tree:
                raise ContentError(f"path {path!r} goes up from a folder that is not in the package")
            real.pop()
            continue
        entry = tree.get("/".join([*real, part]))
        if not isinstance(entry, Link):
            real.append(part)
            continue
        links += 1
        if links > _MAX_LINKS:
            raise ContentError(f"path {path!r} has a link loop")
        if entry.target.startswith("/"):
            raise ContentError(f"path {path!r} has an absolute link target")
        pending.extend(entry.target.split("/")[::-1])
    return "/".join(real) or "."


def is_within(path: str, root: str) -> bool:
    return root in (".", path) or path.startswith(f"{root}/")


def check_links(tree: Mapping[str, Entry], root: str = ".") -> None:
    """Reject a link below ``root`` that resolves to a path outside it."""
    for path, entry in sorted(tree.items()):
        if isinstance(entry, Link) and is_within(path, root) and not is_within(resolve(tree, path), root):
            raise ContentError(f"link {path!r} leaves the package {root!r}")


def digest(tree: Mapping[str, Entry]) -> str:
    """Return a SHA-256 over sorted paths, types, execute bits, and content."""

    def fields(entry: Entry) -> list[str]:
        if isinstance(entry, File):
            return ["executable" if entry.executable else "file", hashlib.sha256(entry.data).hexdigest()]
        return ["link", entry.target] if isinstance(entry, Link) else ["directory"]

    lines = (json.dumps([path, *fields(entry)]) + "\n" for path, entry in sorted(tree.items()))
    return hashlib.sha256("".join(lines).encode("ascii")).hexdigest()


def read_tree(root: Path) -> Tree:
    """Read a directory. A special file raises ContentError."""

    def fail(error: OSError) -> None:
        raise error

    tree: Tree = {}
    # Without ``onerror``, os.walk skips a folder that it cannot read.
    for current, directories, files in os.walk(root, onerror=fail):
        for name in (*directories, *files):
            path = Path(current, name)
            relative = path.relative_to(root).as_posix()
            mode = path.lstat().st_mode
            if stat.S_ISLNK(mode):
                tree[relative] = Link(os.readlink(path))
            elif stat.S_ISDIR(mode):
                tree[relative] = Directory()
            elif stat.S_ISREG(mode):
                tree[relative] = File(path.read_bytes(), bool(mode & stat.S_IXUSR))
            else:
                raise ContentError(f"{path} is a special file")
    return tree


def write_tree(tree: Mapping[str, Entry], root: Path) -> None:
    """Write a tree to a new directory with modes that do not depend on the umask."""
    root.mkdir(parents=True)
    root.chmod(0o755)
    ordered = sorted(tree.items())
    for path, entry in ordered:
        if isinstance(entry, Directory):
            (root / path).mkdir()
            (root / path).chmod(0o755)
    for path, entry in ordered:
        if isinstance(entry, File):
            with (root / path).open("xb") as file:
                file.write(entry.data)
            (root / path).chmod(0o755 if entry.executable else 0o644)
    # Links come last, so no write can go through one.
    for path, entry in ordered:
        if isinstance(entry, Link):
            (root / path).symlink_to(entry.target)


def add_entry(tree: Tree, path: str, entry: Entry) -> None:
    """Add an entry and its parent directories. Reject a second entry at the same path."""
    parent = posixpath.dirname(path)
    if parent and parent not in tree:
        add_entry(tree, parent, Directory())
    if parent and not isinstance(tree[parent], Directory):
        raise ContentError(f"parent of {path!r} is not a directory")
    if path in tree and not (isinstance(entry, Directory) and isinstance(tree[path], Directory)):
        raise ContentError(f"duplicate path {path!r}")
    tree[path] = entry


def subtree(tree: Mapping[str, Entry], folder: str) -> Tree:
    """Return the content of a folder, which can be a link."""
    root = resolve(tree, folder)
    prefix = "" if root == "." else f"{root}/"
    return {path[len(prefix) :]: entry for path, entry in tree.items() if path.startswith(prefix)}


def add_tree(tree: Tree, folder: str, content: Mapping[str, Entry]) -> None:
    """Add content below a folder. An empty content adds nothing."""
    for path, entry in sorted(content.items()):
        add_entry(tree, f"{folder}/{path}", entry)
