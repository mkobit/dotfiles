"""TEMPORARY: move a machine from the earlier plugin bridge to the state file.

Delete this module, its call in the installer, and its tests after each machine has applied once.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Container, Iterable, Mapping

from ai_content.state import Item, State, checked_path
from ai_content.tree import ContentError

if TYPE_CHECKING:
    from pathlib import Path

_STATE = ".local/state/dotfiles"
_OWNERSHIP = f"{_STATE}/agent-plugin-ownership"
_CURSOR = ".cursor/plugins/local"
_MARKER = ".dotfiles-cursor-local"
_TREES = (".local/share/agent-plugins/marketplace", ".local/share/agent-plugins/marketplaces")
_FILES = (
    _OWNERSHIP,
    f"{_STATE}/agent-plugin-capability-ownership.json",
    f"{_STATE}/agent-plugin-deselected",
    f"{_STATE}/agent-plugin-receipts.json",
)
_BRIDGE_MARKETPLACES = ("chezmoi-skills", "dotfiles", "egm", "obsidian-skills")
# Files that name the marketplace folders that a host uses, also when its command is missing
_HOST_FILES = {"claude": ".claude/plugins/known_marketplaces.json", "codex": ".codex/config.toml"}
_OLD_KEYS = {
    "plugin_bridge": "ai.marketplaces, ai.authored_plugins, ai.default_hosts, and ai.environment",
    "plugin_manifest_paths": "nothing. Delete it",
}


def reject_old_keys(catalog: Any) -> None:
    """Stop when the catalog has an old key. To ignore one would remove installed content."""
    if not isinstance(catalog, dict):
        return
    found = [f"ai.{key} is now {new}" for key, new in _OLD_KEYS.items() if key in catalog]
    for key in ("skills", "agents"):
        old = catalog.get(key)
        if isinstance(old, dict) and "external" in old:
            found.append(f'ai.{key}.external is now ai.plugins with kind = "{key}"')
        if isinstance(old, dict) and "hosts" in old:
            found.append(f"ai.{key}.hosts is now ai.archive_hosts")
    plugins = catalog.get("plugins")
    for name, value in sorted(plugins.items()) if isinstance(plugins, dict) else []:
        keys = sorted({"path", "retired"} & set(value)) if isinstance(value, dict) else []
        found.extend(f"ai.plugins.{name}.{key} is not used. Delete it" for key in keys)
    if found:
        raise ContentError(
            "the catalog has old keys. Run chezmoi init, or change the overlay: "
            + "; ".join(found)
            + ". See docs/designs/ai-content-lifecycle.md"
        )


def seed(state: State, home: Path) -> None:
    """Record what the earlier bridge owned. The records have no source, because it is not known."""
    if state.exists:
        return
    path = checked_path(home, _OWNERSHIP)
    for line in path.read_text(encoding="utf-8").splitlines() if path.is_file() else []:
        fields = line.split("\t")
        if len(fields) == 4 and fields[2] in _BRIDGE_MARKETPLACES:
            fields.append("owned")
        # Lines with four fields come from an older format, which also recorded items of other owners.
        if len(fields) != 5 or fields[4] != "owned":
            continue
        kind, host, marketplace, plugin, _ = fields
        if kind == ("plugin" if plugin else "marketplace"):
            state.items[Item(host, marketplace, plugin)] = {}
    try:
        local = checked_path(home, _CURSOR)
    except ContentError:
        return  # The work on Cursor reports it, and the other hosts continue.
    for folder in sorted(local.iterdir()) if local.is_dir() else []:
        marker = folder / _MARKER
        if folder.is_symlink() or marker.is_symlink() or not marker.is_file():
            continue
        if marker.read_bytes() == f"{folder.name}\n".encode():
            state.items[Item("cursor", "dotfiles", folder.name)] = {}


def old_paths(home: Path, registered: Iterable[Path], finished: Container[str]) -> list[Path]:
    """Return the old trees and state files. Return nothing while a host has a marketplace in an old tree."""
    trees = [checked_path(home, path) for path in _TREES]
    roots = [tree.resolve() for tree in trees]
    for path in registered:
        parents: Mapping[Path, None] = dict.fromkeys([path.resolve(), *path.resolve().parents])
        if any(root in parents for root in roots):
            return []
    for host, name in _HOST_FILES.items():
        if host in finished:
            continue  # Its command gave the folders in ``registered``.
        file = home / name
        text = file.read_text(encoding="utf-8", errors="replace") if file.is_file() else ""
        if any(f"{path}/" in f"{text}/".replace('"', "/") for path in _TREES):
            return []
    return [path for path in (*trees, *(checked_path(home, name) for name in _FILES)) if path.exists()]
