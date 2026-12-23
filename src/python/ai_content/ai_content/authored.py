"""Build one tree for each host from the authored source of a marketplace."""

from __future__ import annotations

import contextlib
import json
import re
import stat
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from typing import TYPE_CHECKING, Any, Mapping, Sequence

from ai_content.archive import check_paths
from ai_content.catalog import HOSTS, _check_keys, _flag, _hosts, _installs, _table, check_name
from ai_content.marketplace import HostPackage, Plugin, read_json, render_index
from ai_content.pieces import PluginSkill
from ai_content.tree import (
    ContentError,
    Directory,
    Entry,
    File,
    Link,
    Tree,
    add_entry,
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
}
_PLUGIN_KEYS = {"author", "description", "enabled", "environments", "host_dirs", "hosts", "policy", "skills"}
_MANIFESTS = {
    "antigravity": "plugin.json",
    "claude": ".claude-plugin/plugin.json",
    "codex": ".codex-plugin/plugin.json",
    "cursor": ".cursor-plugin/plugin.json",
}
_INDEXED_HOSTS = ("claude", "codex")
# Top-level names of a package that have a meaning. A different case is the same name on macOS.
_RESERVED = ("skills", *HOSTS, *(path.split("/")[0] for path in _MANIFESTS.values()))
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
    installs: bool
    ignored: bool
    hosts: tuple[str, ...] | None
    environments: tuple[str, ...] | None
    absent: frozenset[str]


_UNDECLARED = _Declaration("", None, {}, True, True, False, None, None, frozenset())


@dataclass(frozen=True)
class Upstream:
    """The skills that authored plugins get from pinned archives."""

    skills: Sequence[PluginSkill] = ()
    # plugin -> source -> skills, also for a source or skill that is not enabled
    declared: Mapping[str, Mapping[str, set[str]]] = field(default_factory=dict)
    failed: set[str] = field(default_factory=set)

    def names(self, plugin: str) -> set[str]:
        return {name for names in self.declared.get(plugin, {}).values() for name in names}

    def check(self, plugin: str) -> None:
        """Stop when a source of the plugin failed. The last good package has skills that this one would not have."""
        failed = sorted(self.failed & set(self.declared.get(plugin, {})))
        if failed:
            raise ContentError(f"plugin {plugin!r} needs {', '.join(failed)}, which failed")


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
    return _Marketplace(
        name=name,
        owner=_text(table, "owner", name, what),
        display_name=_text(table, "display_name", name, what),
        installs=_installs(table, what),
        hosts=_hosts(table["hosts"], f"{what}.hosts") if "hosts" in table else None,
    )


def _parse_host_dirs(value: object, what: str) -> Mapping[str, str]:
    table = _table(value, what)
    _check_keys(table, set(HOSTS), what)
    host_dirs = {host: _folder_name(_text(table, host, "", what), f"{what}.{host}") for host in sorted(table)}
    for host, folder in host_dirs.items():
        # A manifest folder starts with a dot, so _folder_name already rejects it.
        if folder == "skills" or (folder in HOSTS and folder != host):
            raise ContentError(f"{what}.{host}: the package folder cannot be {folder!r}")
    return host_dirs


def _parse_declaration(value: object, what: str) -> _Declaration:
    table = _table(value, what)
    _check_keys(table, _PLUGIN_KEYS, what)
    skills = _table(table.get("skills", {}), f"{what}.skills")
    for skill, state in skills.items():
        _folder_name(skill, f"{what}.skills")
        if state not in ("present", "absent"):
            raise ContentError(f"{what}.skills.{skill} must be present or absent, got {state!r}")
    return _Declaration(
        description=_text(table, "description", "", what),
        author=_text(table, "author", "", what) if "author" in table else None,
        host_dirs=_parse_host_dirs(table.get("host_dirs", {}), f"{what}.host_dirs"),
        enabled=_flag(table, "enabled", True, what),
        installs=_installs(table, what),
        ignored=table.get("policy") == "ignore",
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
    # lstat reports a folder that cannot be read. is_dir does not on each Python version.
    other = [entry.name for entry in entries if not stat.S_ISDIR(entry.lstat().st_mode)]
    if other:
        raise ContentError(f"{root} can contain only folders, found {', '.join(other)}")
    return [entry.name for entry in entries]


def _read_plugin(root: Path) -> Tree:
    # The plugin root README.md is source documentation. A README.md in a host_dirs folder stays.
    return {path: entry for path, entry in read_tree(root).items() if _is_deployed(path) and path != "README.md"}


def _below(tree: Mapping[str, Entry], folder: str) -> Tree:
    prefix = f"{folder}/"
    return {path[len(prefix) :]: entry for path, entry in tree.items() if path.startswith(prefix)}


def _without(tree: Mapping[str, Entry], folders: Sequence[str]) -> Tree:
    return {
        path: entry
        for path, entry in tree.items()
        if not any(path == folder or path.startswith(f"{folder}/") for folder in folders)
    }


def _check_source(tree: Mapping[str, Entry], declaration: _Declaration, upstream: set[str], what: str) -> None:
    """Reject a layout or a declaration that would lose content without a message."""
    folders = sorted(set(declaration.host_dirs.values()))
    roots = ["", *(f"{folder}/" for folder in folders)]
    for root in roots:
        for path in tree:
            name = path[len(root) :]
            if path.startswith(root) and name.casefold() in _RESERVED and name not in _RESERVED:
                raise ContentError(f"{what}: {path!r} must be {name.casefold()!r}")
    for host, folder in declaration.host_dirs.items():
        if not isinstance(tree.get(folder), Directory):
            raise ContentError(f"{what}.host_dirs.{host}: package folder {folder!r} is missing")
        outside = [path for path in tree if path in (host, _MANIFESTS[host]) or path.startswith(f"{host}/")]
        if folder != host and outside:
            raise ContentError(f"{what}: {min(outside)} is outside the package folder {folder!r}")
    skill_roots = [f"{root}{host}skills" for root in roots for host in ("", *(f"{host}/" for host in HOSTS))]
    unknown = sorted(
        skill for skill in declaration.absent - upstream if all(f"{root}/{skill}" not in tree for root in skill_roots)
    )
    if unknown:
        raise ContentError(f"{what}.skills: no skill folder for the absent skills {', '.join(unknown)}")


def _package_root(tree: Mapping[str, Entry], declaration: _Declaration, host: str) -> Tree:
    folder = declaration.host_dirs.get(host)
    if folder is None:
        return _without(tree, sorted(set(declaration.host_dirs.values())))
    return _below(tree, folder)


def _host_content(tree: Mapping[str, Entry], host: str, what: str) -> Tree:
    """Keep the content for one host. Move <host>/skills to skills."""
    others = [other for other in HOSTS if other != host]
    content = _without(tree, [*others, *(_MANIFESTS[other].split("/")[0] for other in others)])
    own = f"{host}/skills"
    if any(isinstance(content.get(path), (File, Link)) for path in (host, own)):
        raise ContentError(f"{what}: {own} must be a folder")
    result = _without(content, [own])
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


def _check_native(package: Mapping[str, Entry], manifest: Mapping[str, Any], name: str, what: str) -> None:
    if manifest.get("name") != name:
        raise ContentError(f"{what}: name must be {name!r}")
    skills = manifest.get("skills", [])
    paths = [skills] if isinstance(skills, str) else skills
    if not isinstance(paths, list) or not all(
        isinstance(path, str) and not path.startswith("/") and _is_folder(package, path) for path in paths
    ):
        raise ContentError(f"{what}: skills must name folders in the package")


def _plugin_package(
    market: _Marketplace,
    name: str,
    declaration: _Declaration,
    host: str,
    source: Mapping[str, Entry],
    skills: Sequence[PluginSkill],
) -> Tree:
    what = f"ai.authored_plugins.{market.name}.{name}"
    content = _host_content(_package_root(source, declaration, host), host, what)
    for skill in skills:
        root = f"skills/{skill.name}"
        if root in content:
            raise ContentError(f"{what}: more than one source has the skill {skill.name!r}")
        add_entry(content, root, Directory())
        content.update({f"{root}/{path}": entry for path, entry in skill.tree.items()})
    package = _without(content, [f"skills/{skill}" for skill in sorted(declaration.absent)])
    path = _MANIFESTS[host]
    native = read_json(package, path)
    if native is None:
        manifest = _manifest(market, name, declaration, host, _skill_names(package, what))
        unversioned: Tree = dict(package)
        add_entry(unversioned, path, _json_file(manifest))
        add_entry(package, path, _json_file({**manifest, "version": f"1.0.0+{digest(unversioned)[:12]}"}))
    else:
        _check_native(package, native, name, f"{what}: {path}")
    check_paths(package)
    for link in sorted(link for link, entry in package.items() if isinstance(entry, Link)):
        # resolve rejects a link that leaves the package.
        target = resolve(package, link)
        if target != "." and target not in package:
            raise ContentError(f"{what}: link {link!r} has no target in the {host} package")
    return package


def _marketplace_packages(
    market: _Marketplace,
    declarations: Mapping[str, _Declaration],
    folder: Path,
    default_hosts: object,
    environment: str,
    upstream: Upstream,
) -> Sequence[tuple[str, HostPackage]]:
    def hosts_or_default(hosts: tuple[str, ...] | None, what: str) -> tuple[str, ...]:
        if hosts is not None:
            return hosts
        if default_hosts is None:
            raise ContentError(f"{what}.hosts is missing and ai.default_hosts is not set")
        return _hosts(default_hosts, "ai.default_hosts")

    folders = _folders(folder)
    if not folders:
        raise ContentError(f"{folder} has no plugin folder")
    # A plugin that gets all its skills from archives has no folder.
    names = sorted({*folders, *(name for name in declarations if name in upstream.declared)})
    missing = sorted(set(declarations) - set(names))
    if missing:
        raise ContentError(f"{folder} has no folder for the declared plugins {', '.join(missing)}")
    market_hosts = hosts_or_default(market.hosts, f"ai.marketplaces.{market.name}")

    packages: dict[str, dict[str, Tree]] = {}
    for name in names:
        _folder_name(name, f"{folder}: plugin folder")
        declaration = declarations.get(name, _UNDECLARED)
        environments = declaration.environments
        excluded = environments is not None and environment not in environments
        # An ignored plugin stays in the tree, because Claude Code reads the tree in place.
        if not declaration.ignored and (excluded or not (declaration.enabled and declaration.installs)):
            continue
        upstream.check(name)
        skills = [skill for skill in upstream.skills if skill.plugin == name and name in declarations]
        source = _read_plugin(folder / name) if name in folders else {}
        _check_source(source, declaration, upstream.names(name), f"ai.authored_plugins.{market.name}.{name}")
        hosts = hosts_or_default(declaration.hosts, f"ai.authored_plugins.{market.name}.{name}")
        for host in sorted(set(hosts) & set(market_hosts)):
            own = [skill for skill in skills if host in skill.hosts]
            if own or name in folders:
                package = _plugin_package(market, name, declaration, host, source, own)
                packages.setdefault(host, {})[name] = package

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
                plugin: _parse_declaration(declaration, f"{what}.{plugin}")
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
        # The build of that marketplace reports the error.
        with contextlib.suppress(OSError):
            for plugin in sorted((root / name).glob("*")):
                if plugin.is_dir() and _is_deployed(plugin.name):
                    owners.setdefault(plugin.name, []).append(name)
    return {
        name: f"duplicate authored plugin {plugin!r} in marketplaces {', '.join(names)}"
        for plugin, names in sorted(owners.items())
        if len(names) > 1
        for name in names
    }


def prepare_authored(
    catalog: Mapping[str, Any], root: Path, upstream: Upstream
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
                market, declarations, root / name, catalog.get("default_hosts"), environment, upstream
            )
        except (ContentError, OSError, UnicodeError, RecursionError) as error:
            errors[name] = str(error)
    return (
        {f"ai.marketplaces.{name}": items for name, items in packages.items()},
        {f"ai.marketplaces.{name}": message for name, message in errors.items()},
    )
