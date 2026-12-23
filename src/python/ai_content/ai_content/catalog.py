"""Validate the merged ``ai`` catalog table."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Mapping

from ai_content.tree import ContentError

HOSTS = ("antigravity", "claude", "codex", "cursor")
_POLICIES = ("install", "remove", "ignore")
_NAME = re.compile(r"[a-z0-9]+(?:[._-][a-z0-9]+)*")
_SOURCE_KEYS = {
    "enabled",  # The answer that the init template keeps for an optional source
    "host",
    "hosts",
    "installation_method",
    "kind",
    "path",  # The current externals use it. Remove it when apply uses this compiler.
    "policy",
    "ref",
    "repo",
    "retired",
    "select",
    "sha256",
    "version",
}
_SELECTION_KEYS = {"enabled", "hosts", "policy"}


@dataclass(frozen=True)
class Selection:
    install: bool
    # The package keeps an ignored plugin, because a host can read the package in place.
    ignored: bool
    hosts: tuple[str, ...]


@dataclass(frozen=True)
class Source:
    name: str
    repo: str
    ref: str
    sha256: str
    version: str | None
    # False for a source that this machine does not select. Its lock is checked anyway.
    install: bool
    hosts: tuple[str, ...]
    # An empty map selects each plugin of the marketplace.
    select: Mapping[str, Selection]


def check_name(value: object, what: str) -> str:
    """Return a name that is safe as one path component on each platform."""
    if not isinstance(value, str) or not _NAME.fullmatch(value):
        raise ContentError(f"{what}: invalid name {value!r}")
    return value


def _table(value: object, what: str) -> Mapping[str, Any]:
    if not isinstance(value, dict):
        raise ContentError(f"{what} must be a table")
    return value


def _check_keys(table: Mapping[str, Any], allowed: set[str], what: str) -> None:
    unknown = sorted(set(table) - allowed)
    if unknown:
        raise ContentError(f"{what}: unknown keys {', '.join(unknown)}")


def _hosts(value: object, what: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(host, str) and host in HOSTS for host in value):
        raise ContentError(f"{what} must be a list with values from {', '.join(HOSTS)}")
    return tuple(sorted(set(value)))


def _installs(table: Mapping[str, Any], what: str) -> bool:
    policy = table.get("policy", "install")
    if policy not in _POLICIES:
        raise ContentError(f"{what}.policy must be one of {', '.join(_POLICIES)}, got {policy!r}")
    return policy == "install"


def _flag(table: Mapping[str, Any], key: str, default: bool, what: str) -> bool:
    value = table.get(key, default)
    if not isinstance(value, bool):
        raise ContentError(f"{what}.{key} must be true or false")
    return value


def _pin(table: Mapping[str, Any], key: str, pattern: str, what: str) -> str:
    value = table.get(key)
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise ContentError(f"{what}.{key} is missing or not valid: {value!r}")
    return value


def _selection(value: object, source_hosts: tuple[str, ...], what: str) -> Selection:
    table = _table(value, what)
    _check_keys(table, _SELECTION_KEYS, what)
    if "enabled" not in table:
        raise ContentError(f"{what}.enabled is missing")
    enabled = _flag(table, "enabled", False, what)
    hosts = _hosts(table["hosts"], f"{what}.hosts") if "hosts" in table else source_hosts
    extra = sorted(set(hosts) - set(source_hosts))
    if extra:
        raise ContentError(f"{what}.hosts has hosts that the source does not have: {', '.join(extra)}")
    return Selection(install=_installs(table, what) and enabled, ignored=table.get("policy") == "ignore", hosts=hosts)


def _parse_source(name: str, value: object, default_hosts: object) -> Source | None:
    """Return one source, or None for a retired source or a kind that has no lock yet."""
    what = f"ai.plugins.{name}"
    table = _table(value, what)
    # Validate first, so a typing error cannot look like a source that is not selected.
    check_name(name, what)
    kind = table.get("kind", "plugins")
    if kind not in ("plugins", "skills", "agents"):
        raise ContentError(f"{what}: unknown kind {kind!r}")
    if kind == "plugins":
        _check_keys(table, _SOURCE_KEYS, what)
    method = table.get("installation_method", "none")
    if method not in ("none", "chezmoi_external"):
        raise ContentError(f"{what}: unsupported installation_method {method!r}")
    installs = _installs(table, what)
    enabled = _flag(table, "enabled", True, what)
    retired = _flag(table, "retired", False, what)
    install = method != "none" and installs and enabled
    if retired or (kind != "plugins" and not install):
        return None
    if kind != "plugins":
        raise ContentError(f"{what}: kind {kind!r} is not supported yet")
    version = table.get("version")
    if version is not None and not isinstance(version, str):
        raise ContentError(f"{what}.version must be a string")
    if "hosts" not in table and default_hosts is None and install:
        raise ContentError(f"{what}.hosts is missing and ai.default_hosts is not set")
    hosts = _hosts(
        table.get("hosts", [] if default_hosts is None else default_hosts),
        f"{what}.hosts" if "hosts" in table else "ai.default_hosts",
    )
    select = {
        check_name(plugin, f"{what}.select"): _selection(selection, hosts, f"{what}.select.{plugin}")
        for plugin, selection in sorted(_table(table.get("select", {}), f"{what}.select").items())
    }
    return Source(
        name=name,
        repo=_pin(table, "repo", r"[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)+", what),
        ref=_pin(table, "ref", r"[0-9a-f]{40}", what),
        sha256=_pin(table, "sha256", r"[0-9a-f]{64}", what),
        version=version,
        install=install,
        hosts=hosts,
        select=select,
    )


def parse_sources(catalog: object) -> tuple[list[Source], dict[str, str]]:
    """Return the valid sources in name order, and an error for each source that is not valid."""
    if not isinstance(catalog, dict) or not isinstance(catalog.get("plugins"), dict):
        raise ContentError("the catalog must be an object with a plugins table")
    sources: list[Source] = []
    errors: dict[str, str] = {}
    for name, value in sorted(catalog["plugins"].items()):
        try:
            source = _parse_source(name, value, catalog.get("default_hosts"))
        except ContentError as error:  # noqa: PERF203 - report each source
            errors[name] = str(error)
        else:
            if source is not None:
                sources.append(source)
    return sources, errors
