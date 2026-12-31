"""Validate the merged ``ai`` catalog table and select the content of this machine."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Mapping, TypeVar

from ai_content.tree import ContentError

HOSTS = ("antigravity", "claude", "codex", "cursor")
_MARKETPLACE_HOSTS = ("claude", "codex")
_NAME = re.compile(r"[a-z0-9]+(?:[._-][a-z0-9]+)*")
_PATH_PART = r"[A-Za-z0-9_][A-Za-z0-9._-]*"
# chezmoi uses ref, sha256, host, and url_format to download the source.
# The updaters use version and tag_format to find a release.
_SOURCE_KEYS = {
    "host",
    "hosts",
    "installation_method",
    "kind",
    "ref",
    "repo",
    "select",
    "sha256",
    "tag_format",
    "url_format",
    "version",
}
_KIND_KEYS = {"plugins": set(), "skills": {"skill_file", "skills_root"}, "agents": {"agents_root"}}
_AUTHORED_KEYS = {"display_name", "hosts", "installation_method", "owner"}
_AUTHORED_PLUGIN_KEYS = {"author", "codex", "description", "hosts", "skills"}
_CODEX_KEYS = {"default_prompt", "display_name", "long_description"}
_DOWNLOAD_KEYS = {"hosts", "installation_method", "plugins", "source_locator"}
_DOWNLOAD_PLUGIN_KEYS = {"description", "hosts"}
_TYPES: Mapping[type, str] = {dict: "a table", list: "a list", str: "a string"}
_T = TypeVar("_T")


@dataclass(frozen=True)
class Selection:
    hosts: tuple[str, ...]
    # The authored plugin that gets an upstream skill. Without it, the skill goes directly to each host.
    plugin: str | None


@dataclass(frozen=True)
class Source:
    """An upstream archive that chezmoi extracted."""

    name: str
    kind: str
    owner: str
    # False for a source that this machine does not select.
    install: bool
    hosts: tuple[str, ...]
    # For plugins, an empty map selects each plugin of the marketplace.
    select: Mapping[str, Selection]
    root: str  # folder of the skills or agents in the archive
    skill_file: str | None  # a file that is a complete skill


@dataclass(frozen=True)
class CodexText:
    """The text that Codex shows for a plugin. None is a field that the catalog does not set."""

    display_name: str | None = None
    long_description: str | None = None
    default_prompt: tuple[str, ...] | None = None


@dataclass(frozen=True)
class AuthoredPlugin:
    hosts: tuple[str, ...]
    description: str = ""
    author: str | None = None
    codex: CodexText = field(default_factory=CodexText)
    # The hosts of a skill that does not go to each host of the plugin
    skills: Mapping[str, tuple[str, ...]] = field(default_factory=dict)


@dataclass(frozen=True)
class Authored:
    """A marketplace that this repository or an overlay owns."""

    name: str
    owner: str
    display_name: str
    hosts: tuple[str, ...]
    plugins: Mapping[str, AuthoredPlugin]


@dataclass(frozen=True)
class Download:
    """A marketplace whose plugins a host installs. A preinstalled marketplace has no locator."""

    name: str
    locator: str
    plugins: Mapping[str, tuple[str, ...]]  # host -> plugins


@dataclass(frozen=True)
class Catalog:
    default_hosts: tuple[str, ...]
    sources: tuple[Source, ...]
    authored: tuple[Authored, ...]
    downloads: tuple[Download, ...]
    ignored: frozenset[str]  # preinstalled marketplaces, which apply does not change
    rendered: Mapping[str, str]  # template path below the authored sources -> its text


def check_name(value: object, what: str) -> str:
    """Return a name that is safe as one path component on each platform."""
    if not isinstance(value, str) or not _NAME.fullmatch(value):
        raise ContentError(f"{what}: invalid name {value!r}")
    return value


def _get(table: Mapping[str, Any], key: str, kind: type[_T], default: _T, what: str) -> _T:
    value = table.get(key, default)
    if not isinstance(value, kind):
        raise ContentError(f"{what}.{key} must be {_TYPES[kind]}")
    return value


def _tables(table: Mapping[str, Any], key: str, what: str) -> list[tuple[str, dict[str, Any]]]:
    tables = _get(table, key, dict, {}, what)
    return [(name, _get(tables, name, dict, {}, f"{what}.{key}")) for name in sorted(tables)]


def _check_keys(table: Mapping[str, Any], allowed: set[str], what: str) -> None:
    unknown = sorted(set(table) - allowed)
    if unknown:
        raise ContentError(f"{what}: unknown keys {', '.join(unknown)}")


def _hosts(table: Mapping[str, Any], default: tuple[str, ...], what: str, key: str = "hosts") -> tuple[str, ...]:
    hosts: list[Any] = _get(table, key, list, list(default), what)
    if not all(host in HOSTS for host in hosts):
        raise ContentError(f"{what}.{key} must be a list with values from {', '.join(HOSTS)}")
    return tuple(host for host in HOSTS if host in hosts)


def _common(hosts: tuple[str, ...], other: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(host for host in hosts if host in other)


def _path(table: Mapping[str, Any], key: str, default: str, what: str) -> str:
    """Return a relative path in an archive, or "." for its top."""
    value = _get(table, key, str, default, what)
    if value != "." and not re.fullmatch(rf"{_PATH_PART}(?:/{_PATH_PART})*", value):
        raise ContentError(f"{what}.{key}: invalid path {value!r}")
    return value


def _selection(name: str, table: Mapping[str, Any], kind: str, hosts: tuple[str, ...], what: str) -> Selection:
    if kind == "agents":  # The name is a path.
        _path({"name": name}, "name", "", what)
    check_name(name.rpartition("/")[2] if kind == "agents" else name, what)
    _check_keys(table, {"hosts"} | ({"plugin"} if kind == "skills" else set()), what)
    return Selection(
        hosts=_common(_hosts(table, hosts, what), hosts),
        plugin=check_name(table["plugin"], f"{what}.plugin") if "plugin" in table else None,
    )


def _parse_source(name: str, table: Mapping[str, Any], default_hosts: tuple[str, ...]) -> Source:
    what = f"ai.plugins.{name}"
    # Validate also a source that is not selected, so a typing error cannot look like one.
    check_name(name, what)
    kind = _get(table, "kind", str, "plugins", what)
    if kind not in _KIND_KEYS:
        raise ContentError(f"{what}: unknown kind {kind!r}")
    _check_keys(table, _SOURCE_KEYS | _KIND_KEYS[kind], what)
    method = table.get("installation_method", "none")
    if method not in ("none", "chezmoi_external"):
        raise ContentError(f"{what}: unsupported installation_method {method!r}")
    hosts = _hosts(table, default_hosts, what)
    select = {
        item: _selection(item, selection, kind, hosts, f"{what}.select.{item}")
        for item, selection in _tables(table, "select", what)
    }
    if kind != "plugins" and not select:
        raise ContentError(f"{what}.select must name each {kind[:-1]}")
    skill_file = _path(table, "skill_file", "", what) if "skill_file" in table else None
    if skill_file is not None and ("skills_root" in table or len(select) != 1):
        raise ContentError(f"{what}.skill_file needs exactly one skill, and no skills_root")
    return Source(
        name=name,
        kind=kind,
        owner=_get(table, "repo", str, "", what).split("/")[0],
        install=method != "none",
        hosts=hosts,
        select=select,
        root=_path(table, f"{kind}_root", "skills" if kind == "skills" else ".", what),
        skill_file=skill_file,
    )


def _parse_authored_plugin(
    name: str, table: Mapping[str, Any], default_hosts: tuple[str, ...], what: str
) -> AuthoredPlugin:
    check_name(name, what)
    _check_keys(table, _AUTHORED_PLUGIN_KEYS, what)
    hosts = _hosts(table, default_hosts, what)
    skills: dict[str, tuple[str, ...]] = {}
    for skill, entry in _tables(table, "skills", what):
        where = f"{what}.skills.{skill}"
        _check_keys(entry, {"hosts"}, where)
        skills[skill] = _hosts(entry, hosts, where)
    return AuthoredPlugin(
        hosts=hosts,
        description=_get(table, "description", str, "", what),
        author=_get(table, "author", str, "", what) if "author" in table else None,
        codex=_codex_text(_get(table, "codex", dict, {}, what), f"{what}.codex"),
        skills=skills,
    )


def _text(table: Mapping[str, Any], key: str, what: str) -> str | None:
    if key not in table:
        return None
    value = _get(table, key, str, "", what)
    if not value:
        raise ContentError(f"{what}.{key} must not be empty")
    return value


def _codex_text(table: Mapping[str, Any], what: str) -> CodexText:
    _check_keys(table, _CODEX_KEYS, what)
    prompts = None
    if "default_prompt" in table:
        prompts = _get(table, "default_prompt", list, [], what)
        if not prompts or not all(isinstance(prompt, str) and prompt for prompt in prompts):
            raise ContentError(f"{what}.default_prompt must be a list of strings that are not empty")
        prompts = tuple(prompts)
    return CodexText(
        display_name=_text(table, "display_name", what),
        long_description=_text(table, "long_description", what),
        default_prompt=prompts,
    )


def _parse_download(name: str, table: Mapping[str, Any], default_hosts: tuple[str, ...], what: str) -> Download:
    _check_keys(table, _DOWNLOAD_KEYS, what)
    locator = _get(table, "source_locator", str, "", what)
    if not locator or locator.startswith("-"):
        raise ContentError(f"{what}.source_locator is missing or not valid: {locator!r}")
    return Download(name, locator, _download_plugins(table, default_hosts, what))


def _download_plugins(
    table: Mapping[str, Any], default_hosts: tuple[str, ...], what: str
) -> dict[str, tuple[str, ...]]:
    hosts = _common(_hosts(table, default_hosts, what), _MARKETPLACE_HOSTS)
    plugins: dict[str, tuple[str, ...]] = dict.fromkeys(hosts, ())
    for plugin, entry in _tables(table, "plugins", what):
        where = f"{what}.plugins.{plugin}"
        check_name(plugin, where)
        _check_keys(entry, _DOWNLOAD_PLUGIN_KEYS, where)
        for host in _common(_hosts(entry, hosts, where), hosts):
            plugins[host] += (plugin,)
    return plugins


def _rendered(value: Mapping[str, Any]) -> dict[str, str]:
    table = _get(value, "rendered", dict, {}, "catalog")
    return {path: _get(table, path, str, "", "rendered") for path in table}


def parse_catalog(value: object) -> Catalog:
    """Return the content that this machine selects. The first error stops the run before a change."""
    if not isinstance(value, dict) or not (value.get("plugins") or value.get("marketplaces")):
        raise ContentError("the catalog declares no plugins and no marketplaces")
    if "default_hosts" not in value:
        raise ContentError("ai.default_hosts is not set")
    default_hosts = _hosts(value, (), "ai", "default_hosts")
    declared = dict(_tables(value, "authored_plugins", "ai"))
    authored: list[Authored] = []
    downloads: list[Download] = []
    ignored: set[str] = set()
    for name, table in _tables(value, "marketplaces", "ai"):
        what = f"ai.marketplaces.{name}"
        check_name(name, what)
        method = table.get("installation_method")
        if method == "preinstalled":  # An overlay can set this on a table that has the keys of another method.
            ignored.add(name)
            declared.pop(name, None)
            if "plugins" in table:  # Another tool registers the marketplace, and apply installs these plugins.
                downloads.append(Download(name, "", _download_plugins(table, default_hosts, what)))
        elif method == "host_download":
            downloads.append(_parse_download(name, table, default_hosts, what))
        elif method != "authored":
            raise ContentError(
                f"{what}.installation_method must be authored, host_download, or preinstalled, got {method!r}"
            )
        else:
            _check_keys(table, _AUTHORED_KEYS, what)
            where = f"ai.authored_plugins.{name}"
            authored.append(
                Authored(
                    name=name,
                    owner=_get(table, "owner", str, name, what),
                    display_name=_get(table, "display_name", str, name, what),
                    hosts=_hosts(table, default_hosts, what),
                    plugins={
                        plugin: _parse_authored_plugin(plugin, entry, default_hosts, f"{where}.{plugin}")
                        for plugin, entry in _tables({name: declared.pop(name, {})}, name, "ai.authored_plugins")
                    },
                )
            )
    if declared:
        raise ContentError(f"ai.authored_plugins.{min(declared)} has no authored marketplace")
    return Catalog(
        default_hosts=default_hosts,
        sources=tuple(_parse_source(name, table, default_hosts) for name, table in _tables(value, "plugins", "ai")),
        authored=tuple(authored),
        downloads=tuple(downloads),
        ignored=frozenset(ignored),
        rendered=_rendered(value),
    )
