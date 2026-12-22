"""Read a pinned tar.gz archive into a tree without trusting its entries.

Python 3.8 has no dependable ``tarfile`` filters, so nothing here calls ``extract``.
"""

from __future__ import annotations

import gzip
import hashlib
import io
import posixpath
import tarfile
import unicodedata
import zlib
from typing import TYPE_CHECKING, Iterable, Mapping

from ai_content.tree import ContentError, Directory, Entry, File, Link, Tree, add_entry, check_links

if TYPE_CHECKING:
    from pathlib import Path


def _is_safe_text(text: str) -> bool:
    """Reject control characters and surrogates. ``str.isprintable`` depends on the Python version."""
    return bool(text) and not any(
        char < " " or "\x7f" <= char <= "\x9f" or "\ud800" <= char <= "\udfff" or char == "\\" for char in text
    )


def _split_name(name: str) -> tuple[str, str]:
    """Return the top directory of a member and the path below it."""
    path = name.rstrip("/")
    if (
        not _is_safe_text(path)
        or path.startswith("/")
        or posixpath.normpath(path) != path
        or path.split("/")[0] in (".", "..")
    ):
        raise ContentError(f"unsafe archive path {name!r}")
    top, _, rest = path.partition("/")
    return top, rest


def _entry(archive: tarfile.TarFile, member: tarfile.TarInfo) -> Entry:
    if member.isdir():
        return Directory()
    if member.issym():
        if not _is_safe_text(member.linkname):
            raise ContentError(f"unsafe link target at {member.name!r}")
        return Link(member.linkname)
    content = archive.extractfile(member) if member.isreg() else None
    if content is None:
        raise ContentError(f"unsupported archive entry type at {member.name!r}")
    return File(content.read(), bool(member.mode & 0o100))


def _check_case(paths: Iterable[str]) -> None:
    """Reject paths that are one file on a case-insensitive or normalizing file system."""
    seen: dict[str, str] = {}
    for path in sorted(paths):
        folded = unicodedata.normalize("NFD", path).casefold()
        other = seen.setdefault(unicodedata.normalize("NFD", folded), path)
        if other != path:
            raise ContentError(f"paths {other!r} and {path!r} differ only in case or Unicode form")


def check_paths(tree: Mapping[str, Entry]) -> None:
    """Apply the name checks of an archive to a tree that does not come from one."""
    for path, entry in sorted(tree.items()):
        if not _is_safe_text(path):
            raise ContentError(f"unsafe path {path!r}")
        if isinstance(entry, Link) and not _is_safe_text(entry.target):
            raise ContentError(f"unsafe link target at {path!r}")
    _check_case(tree)


def read_archive(path: Path, sha256: str) -> Tree:
    """Check the digest, then return the content below the single top directory."""
    try:
        data = path.read_bytes()
    except OSError as error:
        raise ContentError(f"cannot read archive {path}: {error.strerror}") from error
    actual = hashlib.sha256(data).hexdigest()
    if actual != sha256:
        raise ContentError(f"archive {path} has sha256 {actual}, expected {sha256}")

    tree: Tree = {}
    tops = set()
    try:
        content = gzip.decompress(data)
        with tarfile.open(fileobj=io.BytesIO(content), mode="r:", encoding="utf-8") as archive:
            for member in archive:
                top, rest = _split_name(member.name)
                tops.add(top)
                entry = _entry(archive, member)
                if rest:
                    add_entry(tree, rest, entry)
                elif not isinstance(entry, Directory):
                    raise ContentError(f"archive entry {member.name!r} is not below a top directory")
            # tarfile stops without an error at a damaged header, which would drop the remaining files.
            end = content[archive.offset :]
            if not end or end.strip(b"\0"):
                raise ContentError(f"archive {path} is damaged or incomplete")
    except (tarfile.TarError, OSError, EOFError, RecursionError, ValueError, zlib.error) as error:
        raise ContentError(f"cannot read archive {path}: {error}") from error
    if len(tops) != 1:
        raise ContentError(f"archive {path} must have one top directory, found {len(tops)}")
    _check_case(tree)
    check_links(tree)
    return tree
