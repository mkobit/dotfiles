"""Build one tree for each host and marketplace from pinned archives and authored sources."""

from __future__ import annotations

import contextlib
import fcntl
import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Generator, Mapping, Sequence

from ai_content.archive import read_archive
from ai_content.authored import prepare_authored
from ai_content.catalog import parse_source
from ai_content.marketplace import package_for_host
from ai_content.tree import ContentError, Entry, digest, read_tree, write_tree

if TYPE_CHECKING:
    from ai_content.catalog import Source
    from ai_content.marketplace import HostPackage

_STAGING = ".staging"
_PREVIOUS = ".previous"


@dataclass(frozen=True)
class _Build:
    source: Source | None  # None for an authored marketplace
    host: str
    package: HostPackage

    @property
    def name(self) -> str:
        return f"ai.marketplaces.{self.package.marketplace}" if self.source is None else self.source.name

    @property
    def path(self) -> str:
        return f"{self.host}/{self.package.marketplace}"


def _remove(path: Path) -> None:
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
    _remove(previous)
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


def _recover(output: Path) -> None:
    """Finish or undo a replacement that a previous run did not complete."""
    _remove(output / _STAGING)
    for previous in sorted((output / _PREVIOUS).glob("*/*")):
        target = output / previous.relative_to(output / _PREVIOUS)
        if not _exists(target):
            target.parent.mkdir(parents=True, exist_ok=True)
            previous.rename(target)
        _remove_previous(output, previous)


def _publish(tree: Mapping[str, Entry], output: Path, path: str) -> bool:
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
        _remove(output / _STAGING)
    _remove_previous(output, previous)
    return True


@contextlib.contextmanager
def _locked(output: Path) -> Generator[None]:
    output.mkdir(parents=True, exist_ok=True)
    with (output / ".lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _prepare(source: Source, archives: Path) -> list[_Build]:
    tree = read_archive(archives / f"{source.name}.tar.gz", source.sha256)
    packages = ((host, package_for_host(source, host, tree)) for host in source.hosts)
    return [_Build(source, host, package) for host, package in packages if package.plugins]


def _report(build: _Build, changed: bool) -> Mapping[str, Any]:
    source, package = build.source, build.package
    return {
        "source": build.name,
        "host": build.host,
        "marketplace": package.marketplace,
        "generated": package.generated,
        "path": build.path,
        "digest": digest(package.tree),
        "changed": changed,
        "pins": None
        if source is None
        else {"repo": source.repo, "ref": source.ref, "sha256": source.sha256, "version": source.version},
        "plugins": [{"name": plugin.name, "path": plugin.path} for plugin in package.plugins],
    }


def _collisions(builds: Mapping[str, Sequence[_Build]]) -> Mapping[str, str]:
    """Return an error for each source that shares an output path with a different source."""
    owners: dict[str, list[str]] = {}
    for name, items in builds.items():
        for build in items:
            owners.setdefault(build.path, []).append(name)
    return {
        name: f"sources {', '.join(sorted(names))} all build {path}"
        for path, names in sorted(owners.items())
        if len(names) > 1
        for name in names
    }


def compile_catalog(catalog: object, archives: Path, output: Path, authored: Path | None = None) -> Mapping[str, Any]:
    """Build each selected source and return a report.

    A source that fails keeps its last good trees, and the other sources continue. The compiler does
    not delete the tree of a source that is not declared, because a host can still have it registered.
    """
    if not isinstance(catalog, dict) or not isinstance(catalog.get("plugins"), dict):
        raise ContentError("the catalog must be an object with a plugins table")
    errors: dict[str, str] = {}
    builds: dict[str, list[_Build]] = {}
    for name, value in sorted(catalog["plugins"].items()):
        try:
            source = parse_source(name, value, catalog.get("default_hosts"))
            if source is not None:
                builds[name] = _prepare(source, archives)
        except ContentError as error:  # noqa: PERF203 - one bad source must not stop the others
            errors[name] = str(error)
    if authored is not None:
        packages_by_source, authored_errors = prepare_authored(catalog, authored)
        builds.update(
            (name, [_Build(None, host, package) for host, package in items])
            for name, items in packages_by_source.items()
        )
        errors.update(authored_errors)
    errors.update(_collisions(builds))

    packages = []
    with _locked(output):
        _recover(output)
        for name, items in builds.items():
            if name in errors:
                continue
            try:
                # A generator keeps the packages that are complete when a later one fails.
                packages.extend(_report(build, _publish(build.package.tree, output, build.path)) for build in items)
            except (ContentError, OSError, UnicodeError) as error:
                errors[name] = str(error)
    return {
        "packages": packages,
        "errors": [{"source": name, "message": message} for name, message in sorted(errors.items())],
    }
