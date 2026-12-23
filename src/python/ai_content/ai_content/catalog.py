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
    "policy",
    "ref",
    "repo",
    "select",
    "sha256",
    "url",
    "version",
}
_KIND_KEYS = {"plugins": set(), "skills": {"skill_file", "skills_root"}, "agents": {"agents_root"}}
_SELECTION_KEYS = {
    "plugins": {"enabled", "hosts", "policy"},
    "skills": {"enabled", "hosts", "plugin"},
    "agents": {"enabled", "hosts"},
}
_PATH_PART = r"[A-Za-z0-9_][A-Za-z0-9._-]*"


@dataclass(frozen=True)
class Selection:
    install: bool
    # The package keeps an ignored plugin, because a host can read the package in place.
    ignored: bool
    hosts: tuple[str, ...]
    # The authored plugin that gets an upstream skill. Without it, the skill goes directly to each host.
    plugin: str | None = None


@dataclass(frozen=True)
class Source:
    name: str
    kind: str
    repo: str
    ref: str
    sha256: str
    version: str | None
    # False for a source that this machine does not select. Its lock is checked anyway.
    install: bool
    hosts: tuple[str, ...]
    # For plugins, an empty map selects each plugin of the marketplace.
    select: Mapping[str, Selection]
    root: str = "."  # folder of the skills or agents in the archive
    skill_file: str | None = None  # a file that is a complete skill

    @property
    def pins(self) -> Mapping[str, Any]:
        return {"repo": self.repo, "ref": self.ref, "sha256": self.sha256, "version": self.version}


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


def _selection(value: object, source_hosts: tuple[str, ...], kind: str, what: str) -> Selection:
    table = _table(value, what)
    _check_keys(table, _SELECTION_KEYS[kind], what)
    if "enabled" not in table:
        raise ContentError(f"{what}.enabled is missing")
    enabled = _flag(table, "enabled", False, what)
    hosts = _hosts(table["hosts"], f"{what}.hosts") if "hosts" in table else source_hosts
    extra = sorted(set(hosts) - set(source_hosts))
    if extra:
        raise ContentError(f"{what}.hosts has hosts that the source does not have: {', '.join(extra)}")
    return Selection(
        install=_installs(table, what) and enabled,
        ignored=table.get("policy") == "ignore",
        hosts=hosts,
        plugin=check_name(table["plugin"], f"{what}.plugin") if "plugin" in table else None,
    )


def _path(value: object, what: str) -> str:
    """Return a relative path in an archive, or "." for its top."""
    if value == "." or (isinstance(value, str) and re.fullmatch(rf"{_PATH_PART}(?:/{_PATH_PART})*", value)):
        return str(value)
    raise ContentError(f"{what}: invalid path {value!r}")


def _selection_name(name: str, kind: str, what: str) -> str:
    if kind != "agents":
        return check_name(name, what)
    check_name(_path(name, what).rpartition("/")[2], what)
    return name


def _parse_source(name: str, value: object, default_hosts: object) -> Source:
    what = f"ai.plugins.{name}"
    table = _table(value, what)
    # Validate first, so a typing error cannot look like a source that is not selected.
    check_name(name, what)
    kind = table.get("kind", "plugins")
    if not isinstance(kind, str) or kind not in _KIND_KEYS:
        raise ContentError(f"{what}: unknown kind {kind!r}")
    _check_keys(table, _SOURCE_KEYS | _KIND_KEYS[kind], what)
    method = table.get("installation_method", "none")
    if method not in ("none", "chezmoi_external"):
        raise ContentError(f"{what}: unsupported installation_method {method!r}")
    installs = _installs(table, what)
    enabled = _flag(table, "enabled", True, what)
    install = method != "none" and installs and enabled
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
        _selection_name(item, kind, f"{what}.select"): _selection(selection, hosts, kind, f"{what}.select.{item}")
        for item, selection in sorted(_table(table.get("select", {}), f"{what}.select").items())
    }
    if kind != "plugins" and not select:
        raise ContentError(f"{what}.select must name each {kind[:-1]}")
    # The package of a plugin has one owner, so only the plugin can have this policy.
    if table.get("policy") == "ignore" and any(selection.plugin for selection in select.values()):
        raise ContentError(f"{what}: set policy ignore on the authored plugins that get its skills")
    skill_file = _path(table["skill_file"], f"{what}.skill_file") if "skill_file" in table else None
    if skill_file is not None and ("skills_root" in table or len(select) != 1):
        raise ContentError(f"{what}.skill_file needs exactly one skill, and no skills_root")
    return Source(
        name=name,
        kind=kind,
        repo=_pin(table, "repo", r"[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)+", what),
        ref=_pin(table, "ref", r"[0-9a-f]{40}", what),
        sha256=_pin(table, "sha256", r"[0-9a-f]{64}", what),
        version=version,
        install=install,
        hosts=hosts,
        select=select,
        root=_path(table.get(f"{kind}_root", "skills" if kind == "skills" else "."), f"{what}.{kind}_root"),
        skill_file=skill_file,
    )


def parse_sources(catalog: object) -> tuple[list[Source], dict[str, str]]:
    """Return the valid sources in name order, and an error for each source that is not valid."""
    if not isinstance(catalog, dict) or not isinstance(catalog.get("plugins"), dict):
        raise ContentError("the catalog must be an object with a plugins table")
    sources: list[Source] = []
    errors: dict[str, str] = {}
    for name, value in sorted(catalog["plugins"].items()):
        try:
            sources.append(_parse_source(name, value, catalog.get("default_hosts")))
        except ContentError as error:  # noqa: PERF203 - report each source
            errors[name] = str(error)
    return sources, errors
