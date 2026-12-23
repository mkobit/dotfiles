"""Select plugins from an upstream marketplace, or generate one for the host."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Mapping, Sequence

from ai_content.catalog import check_name
from ai_content.tree import (
    ContentError,
    Directory,
    Entry,
    File,
    Tree,
    add_entry,
    add_tree,
    check_links,
    resolve,
    subtree,
)

if TYPE_CHECKING:
    from ai_content.catalog import Source

CLAUDE_INDEX = ".claude-plugin/marketplace.json"
CODEX_INDEX = ".agents/plugins/marketplace.json"
CURSOR_INDEX = ".cursor-plugin/marketplace.json"

# Files in search order. Claude Code and Codex read the marketplace themselves. For Antigravity and
# Cursor, the installer uses it only to find the plugin folders.
_MARKETPLACES = {
    "antigravity": (CLAUDE_INDEX, CODEX_INDEX, CURSOR_INDEX),
    "claude": (CLAUDE_INDEX,),
    "codex": (CODEX_INDEX, CLAUDE_INDEX),
    "cursor": (CURSOR_INDEX, CLAUDE_INDEX, CODEX_INDEX),
}
_MANIFESTS = {
    "antigravity": ("plugin.json",),
    "claude": (".claude-plugin/plugin.json",),
    "codex": (".codex-plugin/plugin.json", "plugin.json"),
    "cursor": (".cursor-plugin/plugin.json",),
}


@dataclass(frozen=True)
class Plugin:
    name: str
    path: str


@dataclass(frozen=True)
class HostPackage:
    source: str  # the declaration, for a message
    host: str
    marketplace: str
    plugins: tuple[Plugin, ...]
    tree: Mapping[str, Entry]


def json_file(value: Mapping[str, Any]) -> File:
    return File((json.dumps(value, indent=2, sort_keys=True) + "\n").encode("utf-8"))


def _unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    value = dict(pairs)
    if len(value) != len(pairs):
        raise ValueError("duplicate keys")  # Hosts do not agree on which one they use
    return value


def read_json(tree: Mapping[str, Entry], path: str) -> Mapping[str, Any] | None:
    real = resolve(tree, path)
    if real != "." and real not in tree:
        return None
    entry = tree.get(real)
    if not isinstance(entry, File):
        raise ContentError(f"{path} is not a file")
    try:
        value = json.loads(entry.data.decode("utf-8"), object_pairs_hook=_unique_keys)
    except (ValueError, RecursionError) as error:
        raise ContentError(f"{path} is not valid JSON: {error}") from error
    if not isinstance(value, dict):
        raise ContentError(f"{path} must contain an object")
    return value


def _first_json(tree: Mapping[str, Entry], paths: tuple[str, ...]) -> tuple[str, Mapping[str, Any]] | None:
    return next(((path, value) for path in paths for value in [read_json(tree, path)] if value is not None), None)


def _plugin_path(tree: Mapping[str, Entry], file: str, name: str, source: object) -> str:
    """Return the plugin folder of an entry. Reject a source that a host would download."""
    path = source
    if file == CODEX_INDEX and isinstance(source, dict) and source.get("source") == "local":
        path = source.get("path")
    if not isinstance(path, str) or not (path == "." or path.startswith("./")) or "\\" in path:
        raise ContentError(f"{file}: plugin {name!r} has a source that is not a relative path: {json.dumps(source)}")
    if ".." in path.split("/"):
        raise ContentError(f"{file}: plugin {name!r} has a source that leaves the package: {path!r}")
    root = resolve(tree, path)
    if root != "." and not isinstance(tree.get(root), Directory):
        raise ContentError(f"{file}: plugin {name!r} has no folder {path!r}")
    # Some hosts copy only this folder, so its links must not need the remainder of the archive.
    check_links(tree, root)
    return "/".join(part for part in path.split("/") if part not in ("", ".")) or "."


def _is_selected(source: Source, name: str, host: str) -> bool:
    if not source.select:
        return True
    selection = source.select.get(name)
    return selection is not None and selection.install and host in selection.hosts


def _check_selection(source: Source, names: set[str], where: str) -> None:
    missing = sorted(name for name, selection in source.select.items() if selection.install and name not in names)
    if missing:
        raise ContentError(f"{where} has no plugin {', '.join(missing)}")


def _use_upstream(source: Source, host: str, tree: Tree, file: str, manifest: Mapping[str, Any]) -> HostPackage:
    metadata = manifest.get("metadata")
    if isinstance(metadata, dict) and "pluginRoot" in metadata:
        raise ContentError(f"{file}: metadata.pluginRoot is not supported")
    entries = manifest.get("plugins")
    if not isinstance(entries, list) or not all(isinstance(entry, dict) for entry in entries):
        raise ContentError(f"{file}: plugins must be a list of objects")
    sources = {check_name(entry.get("name"), f"{file}: plugin"): entry.get("source") for entry in entries}
    if not sources:
        raise ContentError(f"{file} has no plugins")
    if len(sources) != len(entries):
        raise ContentError(f"{file} has duplicate plugin names")
    _check_selection(source, set(sources), file)
    marketplace = check_name(manifest.get("name"), file)
    plugins = tuple(
        Plugin(name, _plugin_path(tree, file, name, sources[name]))
        for name in sorted(sources)
        if _is_selected(source, name, host)
    )
    for plugin in plugins:
        # These hosts read only the plugin folder.
        if host in ("antigravity", "cursor") and _first_json(subtree(tree, plugin.path), _MANIFESTS[host]) is None:
            raise ContentError(f"plugin {plugin.name!r} has no {_MANIFESTS[host][0]}")
    return HostPackage(f"ai.plugins.{source.name}", host, marketplace, plugins, tree)


def add_index(tree: Tree, host: str, name: str, owner: str, display_name: str, plugins: Sequence[Plugin]) -> None:
    """Add a generated marketplace index for Claude Code or Codex. The other hosts read none."""
    if host == "codex":
        entries: list[dict[str, Any]] = [
            {
                "name": plugin.name,
                "source": {"source": "local", "path": f"./{plugin.path}"},
                "policy": {"installation": "AVAILABLE", "authentication": "ON_INSTALL"},
                "category": "Productivity",
            }
            for plugin in plugins
        ]
        index = {"name": name, "interface": {"displayName": display_name}, "plugins": entries}
        add_entry(tree, CODEX_INDEX, json_file(index))
    elif host == "claude":
        entries = [{"name": plugin.name, "source": f"./{plugin.path}"} for plugin in plugins]
        add_entry(tree, CLAUDE_INDEX, json_file({"name": name, "owner": {"name": owner}, "plugins": entries}))


def _generate(source: Source, host: str, tree: Tree) -> HostPackage:
    """Put the unmodified plugin in a folder of a generated marketplace."""
    found = _first_json(tree, _MANIFESTS[host])
    if found is None:
        raise ContentError(f"no marketplace or plugin manifest for {host}")
    file, manifest = found
    name = check_name(manifest.get("name"), file)
    _check_selection(source, {name}, file)
    plugins = (Plugin(name, f"plugins/{name}"),) if _is_selected(source, name, host) else ()
    package: Tree = {}
    add_tree(package, f"plugins/{name}", tree)
    add_index(package, host, source.name, source.owner, source.name, plugins)
    return HostPackage(f"ai.plugins.{source.name}", host, source.name, plugins, package)


def package_for_host(source: Source, host: str, tree: Tree) -> HostPackage:
    found = _first_json(tree, _MARKETPLACES[host])
    return _generate(source, host, tree) if found is None else _use_upstream(source, host, tree, *found)
