"""Derive what each host must hold from the catalog and the build report."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Mapping

from ai_content.catalog import HOSTS, _check_keys, _flag, _hosts, _installs, _table, check_name
from ai_content.tree import ContentError

if TYPE_CHECKING:
    from ai_content.pieces import FolderCopy

_PREFIX = "ai.marketplaces."
_SOURCE_TYPES = ("host-provided", "internal", "public")
_MARKETPLACE_KEYS = {
    "authored",
    "display_name",
    "hosts",
    "order",
    "owner",
    "plugins",
    "policy",
    "source_locator",
    "source_type",
    "trust_class",
}
_PLUGIN_KEYS = {"description", "enabled", "environments", "hosts", "order", "policy"}


@dataclass(frozen=True)
class Plugin:
    name: str
    path: str = "."  # folder in the built tree of the marketplace


@dataclass(frozen=True)
class Marketplace:
    name: str
    source: str  # name of the declaration, as in the build report
    plugins: tuple[Plugin, ...]
    # None for a tree that the compiler built
    source_type: str | None = None
    locator: str = ""
    pins: Mapping[str, Any] | None = None
    order: int = 100


@dataclass
class Desired:
    hosts: dict[str, list[Marketplace]] = field(default_factory=dict)
    # Sources and marketplaces that a person manages, or that failed. The installer does not touch them.
    held_sources: set[str] = field(default_factory=set)
    held_marketplaces: set[str] = field(default_factory=set)
    ignored: set[tuple[str, str]] = field(default_factory=set)  # source, plugin
    # The part of the held sources and marketplaces that has the policy ``ignore``.
    ignored_sources: set[str] = field(default_factory=set)
    ignored_marketplaces: set[str] = field(default_factory=set)
    errors: dict[str, str] = field(default_factory=dict)
    folders: list[FolderCopy] = field(default_factory=list)
    empty: bool = False


def _order(table: Mapping[str, Any], default: int, what: str) -> int:
    order = table.get("order", default)
    if isinstance(order, bool) or not isinstance(order, int):
        raise ContentError(f"{what}.order must be a number")
    return order


def _external(
    name: str, table: Mapping[str, Any], default_hosts: object, environment: object
) -> dict[str, Marketplace]:
    """Return a marketplace that a host downloads, for each of its hosts."""
    what = f"{_PREFIX}{name}"
    _check_keys(table, _MARKETPLACE_KEYS, what)
    source_type, locator = table.get("source_type"), table.get("source_locator", "")
    if source_type not in _SOURCE_TYPES:
        raise ContentError(f"{what}.source_type must be one of {', '.join(_SOURCE_TYPES)}, got {source_type!r}")
    if not isinstance(locator, str) or bool(locator) != (source_type != "host-provided"):
        raise ContentError(f"{what}.source_locator must be set only for an internal or public marketplace")
    if locator.startswith("-"):
        raise ContentError(f"{what}.source_locator is not valid: {locator!r}")
    hosts = _hosts(table.get("hosts", default_hosts), f"{what}.hosts")
    extra = sorted(set(hosts) - {"claude", "codex"})
    if extra and "hosts" in table:
        raise ContentError(f"{what}.hosts has hosts that cannot register a marketplace: {', '.join(extra)}")
    plugins: dict[str, list[tuple[int, str]]] = {host: [] for host in hosts if host not in extra}
    for plugin, value in _table(table.get("plugins", {}), f"{what}.plugins").items():
        where = f"{what}.plugins.{plugin}"
        entry = _table(value, where)
        check_name(plugin, where)
        _check_keys(entry, _PLUGIN_KEYS, where)
        environments = entry.get("environments")
        if environments is not None and not isinstance(environments, list):
            raise ContentError(f"{where}.environments must be a list")
        plugin_hosts = _hosts(entry["hosts"], f"{where}.hosts") if "hosts" in entry else tuple(plugins)
        unknown = sorted(set(plugin_hosts) - set(plugins))
        if unknown:
            raise ContentError(f"{where}.hosts has hosts that the marketplace does not have: {', '.join(unknown)}")
        order = _order(entry, 200, where)
        # Check both, so a wrong value is an error for each policy.
        selected = [_installs(entry, where), _flag(entry, "enabled", True, where)]
        if all(selected) and (environments is None or environment in environments):
            for host in plugin_hosts:
                plugins[host].append((order, plugin))
    order = _order(table, 100, what)
    return {
        host: Marketplace(
            name=name,
            source=what,
            plugins=tuple(Plugin(plugin) for _, plugin in sorted(items)),
            source_type=source_type,
            locator=locator,
            order=order,
        )
        for host, items in plugins.items()
    }


def _ignored(table: Mapping[str, Any]) -> bool:
    return table.get("policy") == "ignore"


def _add_ignored(desired: Desired, sources: Mapping[str, Any], authored: Mapping[str, Any]) -> None:
    for name, value in sources.items():
        if not isinstance(value, dict):
            continue  # The build report has the error.
        if _ignored(value):
            desired.ignored_sources.add(name)
        select = value.get("select")
        for plugin, selection in (select if isinstance(select, dict) else {}).items():
            if isinstance(selection, dict) and _ignored(selection):
                desired.ignored.add((name, plugin))
    for name, plugins in authored.items():
        for plugin, value in (plugins if isinstance(plugins, dict) else {}).items():
            if isinstance(value, dict) and _ignored(value):
                desired.ignored.add((f"{_PREFIX}{name}", plugin))


def _add_marketplace(desired: Desired, name: str, value: object, catalog: Mapping[str, Any]) -> None:
    what = f"{_PREFIX}{name}"
    table = _table(value, what)
    for plugin, entry in _table(table.get("plugins", {}), f"{what}.plugins").items():
        if isinstance(entry, dict) and _ignored(entry):
            desired.ignored.add((what, plugin))
    if _ignored(table):
        desired.ignored_marketplaces.add(name)
    elif _installs(table, what) and table.get("authored") is not True:
        external = _external(name, table, catalog.get("default_hosts"), catalog.get("environment", "default"))
        if any(other.name == name for host in external for other in desired.hosts[host]):
            raise ContentError(f"{what} has the same name as a marketplace that the compiler builds")
        for host, marketplace in external.items():
            desired.hosts[host].append(marketplace)


def derive(catalog: Mapping[str, Any], report: Mapping[str, Any]) -> Desired:
    """Combine the packages of a build report with the marketplaces that hosts download."""
    desired = Desired(hosts={host: [] for host in HOSTS})
    desired.errors = {error["source"]: error["message"] for error in report["errors"]}
    sources = _table(catalog.get("plugins", {}), "ai.plugins")
    marketplaces = _table(catalog.get("marketplaces", {}), "ai.marketplaces")
    desired.empty = not sources and not marketplaces

    for package in report["packages"]:
        desired.hosts[package["host"]].append(
            Marketplace(
                name=package["marketplace"],
                source=package["source"],
                plugins=tuple(Plugin(plugin["name"], plugin["path"]) for plugin in package["plugins"]),
                pins=package["pins"],
            )
        )
    _add_ignored(desired, sources, _table(catalog.get("authored_plugins", {}), "ai.authored_plugins"))
    for name, value in sorted(marketplaces.items()):
        try:
            _add_marketplace(desired, name, value, catalog)
        except ContentError as error:  # noqa: PERF203 - one bad marketplace must not stop the others
            desired.errors[f"{_PREFIX}{name}"] = str(error)
    desired.held_sources |= desired.ignored_sources
    desired.held_marketplaces |= desired.ignored_marketplaces
    for name in desired.errors:
        desired.held_sources.add(name)
        if name.startswith(_PREFIX):
            desired.held_marketplaces.add(name[len(_PREFIX) :])
    desired.folders = [folder for folder in report["folders"] if folder.source not in desired.held_sources]
    for items in desired.hosts.values():
        # A collision with a marketplace that failed must not deliver the other one.
        items[:] = [
            item
            for item in items
            if item.source not in desired.held_sources and item.name not in desired.held_marketplaces
        ]
        items.sort(key=lambda item: (item.order, item.name))
    return desired
