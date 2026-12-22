"""Build one tree for each host from the authored source of a marketplace."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from fnmatch import fnmatchcase
from typing import TYPE_CHECKING, Any, Mapping, Sequence

from ai_content.archive import check_paths
from ai_content.catalog import HOSTS, _check_keys, _flag, _hosts, _installs, _table, check_name
from ai_content.marketplace import HostPackage, Plugin, render_index
from ai_content.tree import (
    ContentError,
    Directory,
    Entry,
    File,
    Link,
    Tree,
    add_entry,
    check_links,
    digest,
    read_tree,
    resolve,
)

if TYPE_CHECKING:
    from pathlib import Path

_MARKETPLACE_KEYS = {
    "authored",
    "display_name",
    "hosts",
    "order",
    "owner",
    "policy",
    # The current catalog has these. The compiler does not use them.
    "source",
    "source_locator",
    "source_type",
    "trust_class",
}
_PLUGIN_KEYS = {"author", "description", "enabled", "environments", "host_dirs", "hosts", "skills"}
_MANIFESTS = {
    "antigravity": "plugin.json",
    "claude": ".claude-plugin/plugin.json",
    "codex": ".codex-plugin/plugin.json",
    "cursor": ".cursor-plugin/plugin.json",
}
_INDEXED_HOSTS = ("claude", "codex")
# Parity with .chezmoiignore.tmpl and ai/plugin-ignore. chezmoi also skips .evals, as each dot entry.
_NOT_DEPLOYED = (
    "*.bazel",
    "*.bzl",
    "*.mdc",
    "*.pyc",
    ".DS_Store",  # macOS adds it, and chezmoi does not deploy it
    ".evals",
    ".gitignore",
    ".gitkeep",
    "AGENTS.md",
    "BUILD",
    "CLAUDE.md",
    "GEMINI.md",
    "RULE.md",
    "__pycache__",
    "expected_*",
    "test_data.toml",
)
_FOLDER = re.compile(r"[a-z0-9][a-z0-9-]*")


@dataclass(frozen=True)
class _Declaration:
    description: str
    author: str | None
    # host -> folder of the plugin that is the package of that host
    host_dirs: Mapping[str, str]
    enabled: bool
    hosts: tuple[str, ...] | None
    environments: tuple[str, ...] | None
    absent: frozenset[str]


_UNDECLARED = _Declaration("", None, {}, True, None, None, frozenset())


@dataclass(frozen=True)
class _Marketplace:
    name: str
    owner: str
    display_name: str
    installs: bool
    hosts: tuple[str, ...] | None


def _text(table: Mapping[str, Any], key: str, default: str, what: str) -> str:
    value = table.get(key, default)
    if not isinstance(value, str):
        raise ContentError(f"{what}.{key} must be a string")
    return value


def _folder_name(value: str, what: str) -> str:
    if not _FOLDER.fullmatch(value):
        raise ContentError(f"{what}: invalid name {value!r}")
    return value


def _strings(value: object, what: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ContentError(f"{what} must be a list of strings")
    return tuple(value)


def _parse_marketplace(name: str, value: object) -> _Marketplace | None:
    """Return an authored marketplace, or None for a marketplace that the compiler does not build."""
    what = f"ai.marketplaces.{name}"
    table = _table(value, what)
    if not _flag(table, "authored", False, what):
        return None
    check_name(name, what)
    _check_keys(table, _MARKETPLACE_KEYS, what)
    for key in ("source", "source_locator", "source_type", "trust_class"):
        _text(table, key, "", what)
    order = table.get("order", 0)
    if not isinstance(order, int) or isinstance(order, bool):
        raise ContentError(f"{what}.order must be an integer")
    return _Marketplace(
        name=name,
        owner=_text(table, "owner", name, what),
        display_name=_text(table, "display_name", name, what),
        installs=_installs(table, what),
        hosts=_hosts(table["hosts"], f"{what}.hosts") if "hosts" in table else None,
    )


def _parse_declaration(name: str, value: object, what: str) -> _Declaration:
    _folder_name(name, what)
    table = _table(value, what)
    _check_keys(table, _PLUGIN_KEYS, what)
    host_dirs = _table(table.get("host_dirs", {}), f"{what}.host_dirs")
    _check_keys(host_dirs, set(HOSTS), f"{what}.host_dirs")
    skills = _table(table.get("skills", {}), f"{what}.skills")
    for skill, state in skills.items():
        if state not in ("present", "absent"):
            raise ContentError(f"{what}.skills.{skill} must be present or absent, got {state!r}")
    return _Declaration(
        description=_text(table, "description", "", what),
        author=_text(table, "author", "", what) if "author" in table else None,
        host_dirs={
            host: _folder_name(_text(host_dirs, host, "", f"{what}.host_dirs"), f"{what}.host_dirs.{host}")
            for host in sorted(host_dirs)
        },
        enabled=_flag(table, "enabled", True, what),
        hosts=_hosts(table["hosts"], f"{what}.hosts") if "hosts" in table else None,
        environments=_strings(table["environments"], f"{what}.environments") if "environments" in table else None,
        absent=frozenset(skill for skill, state in skills.items() if state == "absent"),
    )


def _is_deployed(path: str) -> bool:
    return not any(fnmatchcase(part, pattern) for part in path.split("/") for pattern in _NOT_DEPLOYED)


def _folders(root: Path) -> Sequence[str]:
    """Return the folder names in ``root``. Other entries that are deployed are an error."""
    if root.is_symlink() or not root.is_dir():
        raise ContentError(f"no folder {root}")
    entries = [entry for entry in sorted(root.iterdir()) if _is_deployed(entry.name)]
    other = [entry.name for entry in entries if entry.is_symlink() or not entry.is_dir()]
    if other:
        raise ContentError(f"{root} can contain only folders, found {', '.join(other)}")
    return [entry.name for entry in entries]


def _read_plugin(root: Path) -> Tree:
    """Read one plugin folder, with the same checks as an archive."""
    tree = {path: entry for path, entry in read_tree(root).items() if _is_deployed(path) and path != "README.md"}
    # The plugin root README.md is source documentation. A README.md in a host_dirs folder stays.
    check_paths(tree)
    check_links(tree)
    return tree


def _below(tree: Mapping[str, Entry], folder: str) -> Tree:
    prefix = f"{folder}/"
    return {path[len(prefix) :]: entry for path, entry in tree.items() if path.startswith(prefix)}


def _without(tree: Mapping[str, Entry], folders: Sequence[str]) -> Tree:
    return {
        path: entry
        for path, entry in tree.items()
        if not any(path == folder or path.startswith(f"{folder}/") for folder in folders)
    }


def _package_root(tree: Mapping[str, Entry], declaration: _Declaration, host: str, what: str) -> Tree:
    folder = declaration.host_dirs.get(host)
    if folder is None:
        return _without(tree, sorted(set(declaration.host_dirs.values())))
    if not isinstance(tree.get(folder), Directory):
        raise ContentError(f"{what}.host_dirs.{host}: package folder {folder!r} is missing")
    if folder != host and f"{host}/skills" in tree:
        raise ContentError(f"{what}: {host}/skills is outside the package folder {folder!r}")
    return _below(tree, folder)


def _host_content(tree: Mapping[str, Entry], host: str, what: str) -> Tree:
    """Keep the content for one host, without manifests. Move <host>/skills to skills."""
    others = [other for other in HOSTS if other != host]
    foreign = [*others, *(_MANIFESTS[other].split("/")[0] for other in others)]
    content = _without(tree, [*foreign, _MANIFESTS[host]])
    own = f"{host}/skills"
    if any(isinstance(content.get(path), (File, Link)) for path in (host, own)):
        raise ContentError(f"{what}: {own} must be a folder")
    result = _without(content, [own])
    # The host folder has no purpose after its skills move out.
    if not any(path.startswith(f"{host}/") for path in result):
        result.pop(host, None)
    for path, entry in sorted(_below(content, own).items()):
        add_entry(result, f"skills/{path}", entry)
    return result


def _skill_names(tree: Mapping[str, Entry], what: str) -> Sequence[str]:
    # The skills below a linked folder are not in the tree, so the manifest would omit them.
    if isinstance(tree.get("skills"), (File, Link)):
        raise ContentError(f"{what}: skills must be a folder")
    names = sorted(path for path in _below(tree, "skills") if "/" not in path and _is_folder(tree, f"skills/{path}"))
    return [_folder_name(name, f"{what}: skill folder") for name in names]


def _is_folder(tree: Mapping[str, Entry], path: str) -> bool:
    real = resolve(tree, path)
    return real == "." or isinstance(tree.get(real), Directory)


def _json_file(value: Mapping[str, Any]) -> File:
    return File((json.dumps(value, indent=2, sort_keys=True) + "\n").encode("utf-8"))


def _manifest(
    market: _Marketplace, name: str, declaration: _Declaration, host: str, skills: Sequence[str]
) -> Mapping[str, Any]:
    """Return the manifest without its version."""
    author = market.owner if declaration.author is None else declaration.author
    base = {"name": name, "description": declaration.description, "author": {"name": author}}
    listed = ["./skills"] if host == "antigravity" else "./skills"
    roots = {"skills": listed} if skills else {}
    if host != "codex":
        return {**base, **roots}
    interface = {
        "displayName": name,
        "shortDescription": declaration.description,
        "developerName": author,
        "category": "Productivity",
        **({"capabilities": list(skills)} if skills else {}),
    }
    return {**base, **roots, "interface": interface}


def _plugin_package(
    market: _Marketplace,
    name: str,
    declaration: _Declaration,
    host: str,
    source: Mapping[str, Entry],
) -> Tree:
    what = f"ai.authored_plugins.{market.name}.{name}"
    root = _package_root(source, declaration, host, what)
    content = _host_content(root, host, what)
    package = _without(content, [f"skills/{skill}" for skill in sorted(declaration.absent)])
    path = _MANIFESTS[host]
    native = root.get(path)
    if native is not None:
        if not isinstance(native, File):
            raise ContentError(f"{what}: {path} is not a file")
        add_entry(package, path, native)
    else:
        manifest = _manifest(market, name, declaration, host, _skill_names(package, what))
        unversioned: Tree = dict(package)
        add_entry(unversioned, path, _json_file(manifest))
        add_entry(package, path, _json_file({**manifest, "version": f"1.0.0+{digest(unversioned)[:12]}"}))
    check_paths(package)
    check_links(package)
    return package


def _marketplace_packages(
    market: _Marketplace,
    declarations: Mapping[str, _Declaration],
    folder: Path,
    default_hosts: object,
    environment: str,
) -> Sequence[tuple[str, HostPackage]]:
    def hosts_or_default(hosts: tuple[str, ...] | None, what: str) -> tuple[str, ...]:
        if hosts is not None:
            return hosts
        if default_hosts is None:
            raise ContentError(f"{what}.hosts is missing and ai.default_hosts is not set")
        return _hosts(default_hosts, "ai.default_hosts")

    names = _folders(folder)
    missing = sorted(set(declarations) - set(names))
    if missing:
        raise ContentError(f"{folder} has no folder for the declared plugins {', '.join(missing)}")
    market_hosts = hosts_or_default(market.hosts, f"ai.marketplaces.{market.name}")

    packages: dict[str, dict[str, Tree]] = {}
    for name in names:
        _folder_name(name, f"{folder}: plugin folder")
        declaration = declarations.get(name, _UNDECLARED)
        environments = declaration.environments
        if not declaration.enabled or (environments is not None and environment not in environments):
            continue
        source = _read_plugin(folder / name)
        hosts = hosts_or_default(declaration.hosts, f"ai.authored_plugins.{market.name}.{name}")
        for host in sorted(set(hosts) & set(market_hosts)):
            packages.setdefault(host, {})[name] = _plugin_package(market, name, declaration, host, source)

    def host_package(host: str, plugins: Mapping[str, Tree]) -> HostPackage:
        entries = tuple(Plugin(name, f"plugins/{name}") for name in sorted(plugins))
        tree: Tree = {}
        for plugin in entries:
            add_entry(tree, plugin.path, Directory())
            tree.update({f"{plugin.path}/{path}": entry for path, entry in plugins[plugin.name].items()})
        if host in _INDEXED_HOSTS:
            index, value = render_index(host, market.name, market.owner, market.display_name, entries)
            add_entry(tree, index, _json_file(value))
        return HostPackage(marketplace=market.name, generated=True, plugins=entries, tree=tree)

    return [(host, host_package(host, plugins)) for host, plugins in sorted(packages.items())]


def _declared_marketplaces(
    marketplaces: Mapping[str, Any], declared: Mapping[str, Any]
) -> tuple[Mapping[str, tuple[_Marketplace, Mapping[str, _Declaration]] | None], Mapping[str, str]]:
    """Validate the catalog. A marketplace that must not be built has the value None."""
    authored: dict[str, tuple[_Marketplace, Mapping[str, _Declaration]] | None] = {}
    errors: dict[str, str] = {}
    for name, value in sorted(marketplaces.items()):
        try:
            market = _parse_marketplace(name, value)
            if market is None:
                continue
            authored[name] = None
            what = f"ai.authored_plugins.{name}"
            declarations = {
                plugin: _parse_declaration(plugin, declaration, f"{what}.{plugin}")
                for plugin, declaration in sorted(_table(declared.get(name, {}), what).items())
            }
            if market.installs:
                authored[name] = (market, declarations)
        except ContentError as error:
            errors[name] = str(error)
    for name in sorted(set(declared) - set(authored)):
        errors.setdefault(name, f"ai.authored_plugins.{name} has no authored marketplace")
    return authored, errors


def _duplicates(root: Path, marketplaces: Sequence[str]) -> Mapping[str, str]:
    """Return an error for each marketplace that has a plugin name that another one also has."""
    owners: dict[str, list[str]] = {}
    for name in marketplaces:
        folder = root / name
        # glob ignores a folder that it cannot read. The build of that marketplace reports it.
        for plugin in sorted(folder.glob("*")):
            if plugin.is_dir() and _is_deployed(plugin.name):
                owners.setdefault(plugin.name, []).append(name)
    return {
        name: f"duplicate authored plugin {plugin!r} in marketplaces {', '.join(names)}"
        for plugin, names in sorted(owners.items())
        if len(names) > 1
        for name in names
    }


def prepare_authored(
    catalog: Mapping[str, Any], root: Path
) -> tuple[Mapping[str, Sequence[tuple[str, HostPackage]]], Mapping[str, str]]:
    """Return the host packages and the errors of each authored marketplace.

    ``root`` holds ``<marketplace>/<plugin>/`` folders in their deployed form. Both maps use
    ``ai.marketplaces.<name>`` as the source name.
    """
    marketplaces = _table(catalog.get("marketplaces", {}), "ai.marketplaces")
    declared = _table(catalog.get("authored_plugins", {}), "ai.authored_plugins")
    environment = _text(catalog, "environment", "default", "ai")
    if not root.is_dir():
        raise ContentError(f"authored sources: no folder {root}")

    authored, errors = _declared_marketplaces(marketplaces, declared)
    undeclared = {
        path.name: f"{path} has no authored marketplace"
        for path in sorted(root.iterdir())
        if path.name not in authored and _is_deployed(path.name)
    }
    selected = {name: value for name, value in authored.items() if value is not None}
    errors = {**undeclared, **errors, **_duplicates(root, sorted(selected))}

    packages: dict[str, Sequence[tuple[str, HostPackage]]] = {}
    for name, (market, declarations) in selected.items():
        if name in errors:
            continue
        try:
            packages[name] = _marketplace_packages(
                market, declarations, root / name, catalog.get("default_hosts"), environment
            )
        except (ContentError, OSError, UnicodeError, RecursionError) as error:
            errors[name] = str(error)
    return (
        {f"ai.marketplaces.{name}": items for name, items in packages.items()},
        {f"ai.marketplaces.{name}": message for name, message in errors.items()},
    )
