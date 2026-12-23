"""TEMPORARY: move a machine from an earlier version.

Delete this module and its uses after each machine has applied once.
"""

from __future__ import annotations

from typing import Any, Mapping

from ai_content.tree import ContentError

# The trees and the state of the earlier plugin bridge
OLD_PATHS = (
    ".local/share/agent-plugins",
    ".local/state/dotfiles/agent-plugin-ownership",
    ".local/state/dotfiles/agent-plugin-capability-ownership.json",
    ".local/state/dotfiles/agent-plugin-deselected",
    ".local/state/dotfiles/agent-plugin-receipts.json",
)
_REMOVED = ("order", "source_type")
_OFF = "hosts = [] to turn the item off, and nothing to keep it on"
_OLD_KEYS = {
    "plugin_bridge.capabilities": "ai.marketplaces.<name>.plugins, or ai.authored_plugins.<marketplace>.<plugin>",
    "plugin_bridge.default_hosts": "ai.default_hosts",
    "plugin_bridge.environment": "hosts, which the init template can set for one machine",
    "plugin_bridge.marketplace": "ai.marketplaces.<name>",
    "plugin_bridge.marketplaces": "ai.marketplaces",
    "plugin_bridge.plugins": "ai.marketplaces.<name>.plugins",
    "skills.external": 'ai.plugins with kind = "skills"',
    "skills.hosts": "ai.archive_hosts",
    "agents.external": 'ai.plugins with kind = "agents"',
}
_AUTHORED_KEYS = {"author", "description", "environments", "host_dirs"}


def _old_switches(what: str, table: Any) -> list[str]:
    """Report the keys that installation_method and hosts replace, in each table below ``what``."""
    if not isinstance(table, dict):
        return []
    new = {
        "enabled": _OFF,
        "environments": "hosts, which the init template can set for one machine",
        "authored": 'installation_method = "authored"',
        "policy": 'installation_method = "preinstalled"',
        "host": "archive_host",
        "url": "url_format",
    }
    found = [
        f"{what}.{key} is now {new[key]}" for key in sorted(new) if key in table and not isinstance(table[key], dict)
    ]
    for key, value in sorted(table.items()):
        if value in ("absent", "present"):
            found.append(f"{what}.{key} = {value!r} is now {_OFF}")
        found += _old_switches(f"{what}.{key}", value)
    return found


def reject_old_keys(catalog: Any) -> None:
    """Stop when the catalog has an old key. To ignore one would remove installed content."""
    if not isinstance(catalog, dict):
        return
    found = []
    for path, new in _OLD_KEYS.items():
        table, _, key = path.partition(".")
        old = catalog.get(table)
        if isinstance(old, dict) and key in old:
            found.append(f"ai.{path} is now {new}")
    if "plugin_bridge" in catalog and not any("plugin_bridge" in text for text in found):
        found.append("ai.plugin_bridge is not used. Delete it")
    if "plugin_manifest_paths" in catalog:
        found.append("ai.plugin_manifest_paths is not used. Delete it")
    plugins = catalog.get("plugins")
    for name, value in sorted(plugins.items()) if isinstance(plugins, dict) else []:
        keys = set(value) if isinstance(value, dict) else set()
        if keys & _AUTHORED_KEYS:
            found.append(
                f"ai.plugins.{name} ({', '.join(sorted(keys & _AUTHORED_KEYS))}) is now "
                f"ai.authored_plugins.<marketplace>.{name}"
            )
        found.extend(f"ai.plugins.{name}.{key} is not used. Delete it" for key in sorted(keys & {"path", "retired"}))
    marketplaces = catalog.get("marketplaces")
    for name, value in sorted(marketplaces.items()) if isinstance(marketplaces, dict) else []:
        if isinstance(value, dict) and value.get("source_type") == "host-provided":
            found.append(f'ai.marketplaces.{name}: replace the keys with installation_method = "preinstalled"')
        elif isinstance(value, dict):
            found.extend(f"ai.marketplaces.{name}.{key} is not used. Delete it" for key in _REMOVED if key in value)
    for table in ("authored_plugins", "marketplaces", "plugins"):
        found += _old_switches(f"ai.{table}", catalog.get(table))
    if found:
        raise ContentError(
            "the catalog has old keys. Run chezmoi init, or change the overlay: "
            + "; ".join(found)
            + ". See docs/designs/ai-content-lifecycle.md"
        )


def from_version_1(value: Mapping[str, Any]) -> dict[str, str]:
    """Convert the records of the first state file, so that apply can remove what is not declared now."""
    items = {path: record["host"] for path, record in value.get("folders", {}).items()}
    for record in value["items"]:
        host, marketplace, plugin = record["host"], record["marketplace"], record.get("plugin", "")
        if host == "cursor":
            items[f".cursor/plugins/local/{plugin}"] = host
        elif host == "antigravity":
            items[f"{host}:{plugin}"] = record.get("digest") or ""
        elif plugin:
            items[f"{host}:{plugin}@{marketplace}"] = record.get("digest") or ""
        else:
            items[f"{host}:{marketplace}"] = record.get("locator") or ""
    return items
