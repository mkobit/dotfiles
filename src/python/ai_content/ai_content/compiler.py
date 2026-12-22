"""Build one tree for each host and marketplace from pinned archives and authored sources."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterable, Mapping, Sequence

from ai_content.authored import Upstream, prepare_authored
from ai_content.catalog import parse_sources
from ai_content.lock import read_locked_archive
from ai_content.marketplace import package_for_host
from ai_content.pieces import FolderCopy, PluginSkill, take_agents, take_skills
from ai_content.publish import locked, publish, recover
from ai_content.tree import ContentError, digest

if TYPE_CHECKING:
    from ai_content.catalog import Source
    from ai_content.marketplace import HostPackage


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


def _prepare(source: Source, archives: Path, locks: Path) -> list[_Build]:
    tree = read_locked_archive(source, archives, locks)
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
        "pins": None if source is None else source.pins,
        "plugins": [{"name": plugin.name, "path": plugin.path} for plugin in package.plugins],
    }


def _taken(
    builds: Mapping[str, Sequence[_Build]], owners: Mapping[str, str], errors: Mapping[str, str]
) -> Mapping[str, str]:
    """Return an error for each source that would replace the last good tree of a source that failed."""
    return {
        name: f"{build.path} holds the last good tree of {owners[build.path]}, which failed"
        for name, items in builds.items()
        for build in items
        if owners.get(build.path, name) != name and owners[build.path] in errors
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


def _declared_skills(catalog: Mapping[str, Any]) -> Mapping[str, Mapping[str, set[str]]]:
    """Return plugin -> source -> upstream skills, also of a source or skill that is not enabled or not valid."""
    found: dict[str, dict[str, set[str]]] = {}
    for name, source in catalog["plugins"].items():
        select = source.get("select") if isinstance(source, dict) and source.get("kind") == "skills" else None
        for skill, selection in select.items() if isinstance(select, dict) else []:
            plugin = selection.get("plugin") if isinstance(selection, dict) else None
            if isinstance(plugin, str):
                found.setdefault(plugin, {}).setdefault(name, set()).add(skill)
    return found


def _check_targets(catalog: Mapping[str, Any], source: Source, skills: Iterable[PluginSkill]) -> None:
    """Reject a skill for a plugin that no authored marketplace declares, because it would go nowhere."""
    declared = catalog.get("authored_plugins", {})
    for skill in skills:
        markets = [name for name, plugins in declared.items() if isinstance(plugins, dict) and skill.plugin in plugins]
        if len(markets) != 1:
            raise ContentError(
                f"ai.plugins.{source.name}.select.{skill.name}.plugin: "
                f"declare {skill.plugin!r} in one table of ai.authored_plugins, found {len(markets)}"
            )


def _copy_errors(copies: Sequence[FolderCopy]) -> Mapping[str, str]:
    """Return an error for each source that shares a target folder."""
    owners: dict[str, list[str]] = {}
    for copy in copies:
        owners.setdefault(copy.path, []).append(copy.source)
    return {
        name: f"{path} has more than one source: {', '.join(names)}"
        for path, names in sorted(owners.items())
        if len(names) > 1
        for name in names
    }


def compile_catalog(
    catalog: Any,
    archives: Path,
    locks: Path,
    output: Path,
    authored: Path | None = None,
    owners: Mapping[str, str] | None = None,
    skip_hosts: Sequence[str] = (),
) -> Mapping[str, Any]:
    """Build each selected source and return a report.

    A source that fails keeps its last good trees, and the other sources continue. The compiler does
    not delete the tree of a source that is not declared, because a host can still have it registered.
    A host in ``skip_hosts`` keeps its trees, because it can read them in place.
    ``owners`` maps each ``<host>/<marketplace>`` path to the source that built it before.
    The direct skills and the agents are in ``folders``. The installer writes them to the home directory.
    """
    sources, errors = parse_sources(catalog)
    builds: dict[str, list[_Build]] = {}
    folders: list[FolderCopy] = []
    skills: list[PluginSkill] = []
    for source in sources:
        try:
            if not source.install:
                continue
            if source.kind == "plugins":
                builds[source.name] = _prepare(source, archives, locks)
                continue
            tree = read_locked_archive(source, archives, locks)
            if source.kind == "agents":
                folders.extend(take_agents(source, tree))
                continue
            for_plugins, direct = take_skills(source, tree)
            _check_targets(catalog, source, for_plugins)
            skills.extend(for_plugins)
            folders.extend(direct)
        except (ContentError, RecursionError) as error:
            errors[source.name] = str(error)
    errors.update(_copy_errors(folders))
    if authored is not None:
        packages_by_source, authored_errors = prepare_authored(
            catalog, authored, Upstream(skills, _declared_skills(catalog), set(errors))
        )
        builds.update(
            (name, [_Build(None, host, package) for host, package in items])
            for name, items in packages_by_source.items()
        )
        errors.update(authored_errors)
    errors.update(_collisions(builds))
    errors.update(_taken(builds, owners or {}, errors))

    packages = []
    with locked(output):
        recover(output)
        for name, items in builds.items():
            if name in errors:
                continue
            try:
                # A generator keeps the packages that are complete when a later one fails.
                packages.extend(
                    _report(build, publish(build.package.tree, output, build.path))
                    for build in items
                    if build.host not in skip_hosts
                )
            except (ContentError, OSError, UnicodeError) as error:
                errors[name] = str(error)
    return {
        "packages": packages,
        "folders": [folder for folder in folders if folder.source not in errors],
        "errors": [{"source": name, "message": message} for name, message in sorted(errors.items())],
    }
