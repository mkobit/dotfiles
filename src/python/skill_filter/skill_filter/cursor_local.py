"""Install authored packages in the directory Cursor reads on startup."""

from __future__ import annotations

import fcntl
import filecmp
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path
from typing import AbstractSet, Optional

PACKAGE_PARENT = Path(".local/share/agent-plugins")
MARKETPLACE = PACKAGE_PARENT / "marketplace"
MARKER = ".dotfiles-cursor-local"
NAME = re.compile(r"[a-z0-9][a-z0-9-]*")
# Unmarked copies that the shell installer of 2026-12-02 left behind, by _digest.
# The digest binds removal to the exact installed bytes, so edited or manual plugins stay.
# Delete this table and its use when the machines that ran that installer are clean.
RETIRED = {
    "anthropics-skills": "07207c6a71cc0c4549a1b497f97b9e5bd024e17668de3cb8cf96a03a4df69dca",
    "developer-essentials": "b6360406ff0998f52f09ba9e8e3b119a1355991c5a3a5bc4159665469e4d07d9",
    "dotnet-contribution": "46aec9472e74f46c123dd319f7b072a048fd46ed14d3573d7a85e81b2beab69b",
    "llm-application-dev": "0854adfd215b637c6180f1d0baec5cfb1033b3456f8bb0af3a71f0924f731c54",
    "machine-learning-ops": "701a54abfdb490dc5ae7b8d4803bcc2514ba8d7012ed9602c9800ae97969dce3",
    "mkobit-dotfiles": "2b41352222b69da5259bd146e8086630c759b6acf584f94c28319cc0da047995",
    "systems-programming": "2b7d7cd69459a17f842b8c55bf3a47837cfad04b481b26cce2d90b155c21bfd2",
}


def _checked_path(root: Path, relative: Path) -> Path:
    """Refuse symbolic links on the way to an install or source directory."""
    for part in relative.parts:
        if part in ("..", "/"):
            raise ValueError(f"Invalid relative path {relative}")
        root = root / part
        if root.is_symlink():
            raise ValueError(f"Refusing symbolic link {root}")
    return root


def _matches(source: Path, target: Path, *, package_root: bool = False) -> bool:
    if source.is_symlink() or target.is_symlink():
        return (
            source.is_symlink()
            and target.is_symlink()
            and os.readlink(source) == os.readlink(target)
        )
    if source.is_dir() and target.is_dir():
        entries = {entry.name for entry in target.iterdir()}
        if package_root:
            entries.discard(MARKER)
        files = list(source.iterdir())
        return entries == {file.name for file in files} and all(
            _matches(file, target / file.name) for file in files
        )
    return (
        source.is_file()
        and target.is_file()
        and source.stat().st_mode == target.stat().st_mode
        and filecmp.cmp(source, target, shallow=False)
    )


def _owned(target: Path) -> bool:
    marker = target / MARKER
    return (
        not target.is_symlink()
        and not marker.is_symlink()
        and marker.is_file()
        and marker.read_bytes() == (target.name + "\n").encode()
    )


def _digest(root: Path) -> Optional[str]:
    """Hash all paths and file bytes, or return None for links and special files."""
    if root.is_symlink() or not root.is_dir():
        return None
    digest = hashlib.sha256()
    for relative, path in sorted(
        (path.relative_to(root).as_posix(), path) for path in root.rglob("*")
    ):
        if path.is_symlink() or not (path.is_dir() or path.is_file()):
            return None
        content = (
            "directory"
            if path.is_dir()
            else hashlib.sha256(path.read_bytes()).hexdigest()
        )
        digest.update(f"{relative}\0{content}\0".encode())
    return digest.hexdigest()


def _sweep_unowned(local: Path, declared: AbstractSet[str]) -> None:
    """Remove unchanged retired copies and report the other unmarked plugins."""
    for target in sorted(local.iterdir()):
        if (
            target.name.startswith(".")
            or target.name in declared
            or not target.is_dir()
            or _owned(target)
        ):
            continue
        expected = RETIRED.get(target.name)
        if expected is not None and _digest(target) == expected:
            shutil.rmtree(target)
            print(f"Removed retired Cursor plugin copy {target}", file=sys.stderr)
        else:
            print(
                f"Unowned Cursor plugin {target}: dotfiles does not manage it. "
                "Remove it manually if you do not use it.",
                file=sys.stderr,
            )


def _install(source: Path, target: Path) -> None:
    if not source.is_dir() or not (source / ".cursor-plugin/plugin.json").is_file():
        raise ValueError(f"Missing Cursor package in {source}")
    if (source / MARKER).exists() or (source / MARKER).is_symlink():
        raise ValueError(
            f"Cursor package contains the reserved ownership marker {source / MARKER}"
        )
    if target.exists() or target.is_symlink():
        if not _owned(target):
            print(f"Keeping unmanaged Cursor plugin {target}", file=sys.stderr)
            return
        if _matches(source, target, package_root=True):
            return
    with tempfile.TemporaryDirectory(
        prefix=".dotfiles-", dir=target.parent
    ) as temporary:
        staged, previous = Path(temporary) / "new", Path(temporary) / "old"
        shutil.copytree(source, staged, symlinks=True)
        (staged / MARKER).write_text(target.name + "\n", encoding="utf-8")
        if target.exists():
            target.rename(previous)
        try:
            staged.rename(target)
        except OSError:
            if previous.exists():
                previous.rename(target)
            raise


def _previous_manifest(directory: Path, filename: str) -> dict[str, object]:
    path = directory / ".cursor-plugin" / filename
    if path.parent.is_symlink() or path.is_symlink() or not path.is_file():
        return {}
    try:
        manifest = json.loads(path.read_bytes())
    except ValueError:
        return {}
    return manifest if isinstance(manifest, dict) else {}


def _adopt(marketplace: Path, local: Path) -> None:
    """Recognize legacy copies while their previous package and index still exist."""
    plugins = marketplace / "plugins"
    entries = _previous_manifest(marketplace, "marketplace.json").get("plugins")
    if plugins.is_symlink() or not isinstance(entries, list):
        return
    for entry in entries:
        name = entry.get("name") if isinstance(entry, dict) else None
        if (
            not isinstance(name, str)
            or not NAME.fullmatch(name)
            or entry.get("source") != f"./plugins/{name}"
        ):
            continue
        source, target = plugins / name, local / name
        marker = target / MARKER
        if (
            target.is_dir()
            and not target.is_symlink()
            and not marker.exists()
            and not marker.is_symlink()
            and not source.is_symlink()
            and _previous_manifest(source, "plugin.json").get("name") == name
            and _matches(source, target)
        ):
            with marker.open("x", encoding="utf-8") as stream:
                stream.write(name + "\n")


def reconcile(
    destination: Path,
    packages: Optional[dict[str, str]],
    external: AbstractSet[str] = frozenset(),
) -> None:
    """Adopt previous copies if packages is None, otherwise reconcile the selected packages.

    Chezmoi externals install the external plugins, so they are not unowned.
    """
    local = _checked_path(destination, Path(".cursor/plugins/local"))
    if not local.exists() and (packages is None or not packages):
        return
    local.mkdir(parents=True, exist_ok=True)
    lock = os.open(local, os.O_RDONLY)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if packages is None:
            _adopt(_checked_path(destination, MARKETPLACE), local)
            return
        for name, package in packages.items():
            if not NAME.fullmatch(name):
                raise ValueError(f"Invalid Cursor plugin name {name!r}")
            relative = Path(package)
            if PACKAGE_PARENT not in relative.parents:
                raise ValueError(
                    f"Cursor package must be under {PACKAGE_PARENT}: {package}"
                )
            source = _checked_path(destination, relative)
            _install(source, local / name)
        for target in local.iterdir():
            if (
                NAME.fullmatch(target.name)
                and target.name not in packages
                and _owned(target)
            ):
                shutil.rmtree(target)
        _sweep_unowned(local, set(packages) | set(external))
    finally:
        os.close(lock)


if __name__ == "__main__":
    try:
        if sys.argv[2:] == ["--adopt"]:
            reconcile(Path(sys.argv[1]), None)
        else:
            reconcile(Path(sys.argv[1]), json.load(sys.stdin), set(sys.argv[2:]))
    except (OSError, ValueError) as error:
        sys.exit(f"Cursor plugin install failed: {error}")
