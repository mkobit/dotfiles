"""Build the packages of each host in memory, from the extracted archives and the authored sources."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Sequence

from ai_content.authored import build_authored
from ai_content.marketplace import package_for_host
from ai_content.pieces import CURSOR_PLUGINS, FolderCopy, take_agents, take_skills
from ai_content.tree import ContentError, check_links, read_tree, subtree

if TYPE_CHECKING:
    from pathlib import Path

    from ai_content.catalog import Catalog, Source
    from ai_content.marketplace import HostPackage
    from ai_content.pieces import PluginSkill
    from ai_content.tree import Tree


@dataclass(frozen=True)
class Build:
    packages: Sequence[HostPackage]
    # Folders that go directly to a host: skills, agents, and Cursor plugins
    folders: Sequence[FolderCopy]


def _read_source(source: Source, root: Path) -> Tree:
    if not root.is_dir():
        raise ContentError(f"no folder {root}. Run chezmoi apply --exclude scripts")
    tree = read_tree(root)
    check_links(tree)
    return tree


def _check_unique(build: Build, catalog: Catalog) -> None:
    claims = [(f"{package.host} marketplace {package.marketplace}", package.source) for package in build.packages]
    claims += [
        (f"{host} marketplace {download.name}", f"ai.marketplaces.{download.name}")
        for download in catalog.downloads
        for host in download.plugins
    ]
    # Antigravity has one name space for all plugins.
    claims += [
        (f"antigravity plugin {plugin.name}", package.source)
        for package in build.packages
        if package.host == "antigravity"
        for plugin in package.plugins
    ]
    claims += [(folder.path, folder.source) for folder in build.folders]
    owners: dict[str, str] = {}
    for what, source in claims:
        if what in owners:
            raise ContentError(f"{what} has more than one source: {owners[what]}, {source}")
        owners[what] = source


def compile_catalog(catalog: Catalog, sources: Path, authored: Path) -> Build:
    """Build all content. An error in one source stops the run, so nothing changes."""
    packages: list[HostPackage] = []
    folders: list[FolderCopy] = []
    skills: list[PluginSkill] = []
    for source in catalog.sources:
        if not source.install:
            continue
        try:
            tree = _read_source(source, sources / source.name)
            if source.kind == "plugins":
                packages += [package_for_host(source, host, tree) for host in source.hosts]
            elif source.kind == "agents":
                folders += take_agents(source, tree)
            else:
                for_plugins, direct = take_skills(source, tree)
                skills += for_plugins
                folders += direct
        except ContentError as error:
            raise ContentError(f"ai.plugins.{source.name}: {error}") from error
    packages += build_authored(catalog, authored, skills)
    packages = [item for item in packages if item.plugins and item.marketplace not in catalog.ignored]
    folders += [
        FolderCopy(package.source, "cursor", f"{CURSOR_PLUGINS}/{plugin.name}", subtree(package.tree, plugin.path))
        for package in packages
        if package.host == "cursor"
        for plugin in package.plugins
    ]
    build = Build(packages, folders)
    _check_unique(build, catalog)
    return build
