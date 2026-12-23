"""Read and change plugins through the command line of each host."""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping

from ai_content._compat import override
from ai_content.tree import ContentError, Directory, Entry, Link, Tree, digest, is_within, read_tree, resolve

_TIMEOUT = 600  # A host can clone a marketplace.
# Claude Code uses these marketplace names for plugins that do not come from a marketplace.
_NO_MARKETPLACE = ("builtin", "claude-plugin-test", "inline", "skills-dir", "synced")
# Files that a host writes at the top of its copy.
_HOST_FILES = (".in_use", ".orphaned_at")


class HostUnavailableError(Exception):
    """Raised when the command of a host is not installed."""


@dataclass(frozen=True)
class Installed:
    enabled: bool
    version: str | None
    path: Path | None  # the folder that the host reads, or for Codex the source folder


def host_environment(home: Path) -> dict[str, str]:
    """Return an environment that keeps a host inside ``home``."""
    environment = {**os.environ, "HOME": str(home)}
    if home.resolve() != Path.home().resolve():
        # These point to the configuration of the real home.
        for name in ("CLAUDE_CONFIG_DIR", "CODEX_HOME"):
            environment.pop(name, None)
    return environment


def _path(value: object) -> Path | None:
    return Path(value) if isinstance(value, str) and value else None


def read_table(path: Path) -> Mapping[str, Any]:
    """Return a JSON object, or an empty one when the file is absent or not valid."""
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _log(text: str) -> None:
    with contextlib.suppress(OSError):
        print(f"ai-content: {text}", file=sys.stderr, flush=True)


def _check_listed(path: Path, key: str | None, listed: set[str]) -> None:
    """Refuse a list that omits an entry of its file. Claude Code lists nothing when it cannot read one entry."""
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return
    except (OSError, ValueError) as error:
        raise ContentError(f"{path} is not valid: {error}") from error
    entries = value.get(key) if key is not None and isinstance(value, dict) else value
    if not isinstance(entries, dict):
        raise ContentError(f"{path} is not valid")
    omitted = sorted(name for name, entry in entries.items() if entry and name not in listed)
    if omitted:
        raise ContentError(f"claude does not list {', '.join(omitted)}, which {path} has")


class Cli:
    """The command of one host. A dry run records each change and does not make it."""

    name = ""
    # Not for Claude Code, where a removal deletes the options, secrets, and data of the plugins.
    removes_marketplace_first = False

    def __init__(self, home: Path, *, dry_run: bool) -> None:
        self.home = home
        self.dry_run = dry_run
        self.actions: list[str] = []
        self.environment = host_environment(home)
        self._plugins: dict[str, Installed] | None = None
        self._marketplaces: dict[str, Path | None] | None = None
        # Marketplaces that the host provides itself, as the last list shows them.
        self.built_in: set[str] = set()

    def call(self, *arguments: str) -> str:
        command = shutil.which(self.command, path=self.environment.get("PATH"))
        if command is None:
            raise HostUnavailableError(self.command)
        # The operation has one word, or two for a marketplace. The arguments can hold a private location.
        operation = " ".join(arguments[: 2 if arguments[0] == "marketplace" else 1])
        started = time.monotonic()
        _log(f"{self.command} {operation}: start")
        status: int | None = None
        try:
            result = subprocess.run(
                [command, "plugin", *arguments],
                capture_output=True,
                check=False,
                cwd=self.home,
                encoding="utf-8",
                env=self.environment,
                errors="replace",
                stdin=subprocess.DEVNULL,
                timeout=_TIMEOUT,
            )
            status = result.returncode
        except (OSError, subprocess.TimeoutExpired) as error:
            raise ContentError(f"{self.command} plugin {' '.join(arguments)}: {error}") from error
        finally:
            _log(f"{self.command} {operation}: end status={status} seconds={time.monotonic() - started:.1f}")
        if result.returncode:
            detail = result.stderr.strip() or result.stdout.strip()
            raise ContentError(f"{self.command} plugin {' '.join(arguments)} failed: {detail}")
        return result.stdout

    @property
    def command(self) -> str:
        return self.name

    def change(self, *arguments: str) -> None:
        """Make a change and discard what the last list returned."""
        self.actions.append(f"{self.command} plugin {' '.join(arguments)}")
        if not self.dry_run:
            self._plugins = self._marketplaces = None
            self.call(*arguments)

    def register(self, name: str, locator: str) -> None:
        """Add a marketplace, or move it to a new path."""
        if self.removes_marketplace_first and name in self.marketplaces:
            self.change("marketplace", "remove", name)
        self.change("marketplace", "add", locator)

    def note(self, text: str) -> None:
        """Record a change that needs no command."""
        self.actions.append(text)

    def _list(self, *arguments: str) -> Any:
        try:
            return json.loads(self.call(*arguments, "list", "--json"))
        except ValueError as error:
            raise ContentError(f"{self.command} returned a plugin list that is not JSON") from error

    @property
    def plugins(self) -> Mapping[str, Installed]:
        """Return the installed plugins by ``<plugin>@<marketplace>``."""
        if self._plugins is None:
            try:
                self._plugins = self._read_plugins()
            except (AttributeError, KeyError, TypeError) as error:
                raise ContentError(f"{self.command} returned an unknown plugin list: {error!r}") from error
        return self._plugins

    @property
    def marketplaces(self) -> Mapping[str, Path | None]:
        """Return the registered marketplaces, with the folder of each local one."""
        if self._marketplaces is None:
            try:
                self._marketplaces = self._read_marketplaces()
            except (AttributeError, KeyError, TypeError) as error:
                raise ContentError(f"{self.command} returned an unknown marketplace list: {error!r}") from error
        return self._marketplaces

    def _read_plugins(self) -> dict[str, Installed]:
        raise NotImplementedError

    def _read_marketplaces(self) -> dict[str, Path | None]:
        raise NotImplementedError


class Claude(Cli):
    name = "claude"

    def __init__(self, home: Path, *, dry_run: bool) -> None:
        super().__init__(home, dry_run=dry_run)
        # Marketplaces that a project uses. Their removal also removes the project plugins.
        self.project_marketplaces: set[str] = set()
        self._folders: dict[str, Path | None] = {}

    @override
    def _read_plugins(self) -> dict[str, Installed]:
        items = self._list()
        _check_listed(claude_plugins(self.home) / "installed_plugins.json", "plugins", {item["id"] for item in items})
        plugins = {}
        self.project_marketplaces.clear()
        for item in items:
            marketplace = item["id"].rpartition("@")[2]
            if marketplace in _NO_MARKETPLACE or "installPath" not in item:
                continue
            if item["scope"] != "user":
                self.project_marketplaces.add(marketplace)
                continue
            path = _path(item.get("readFromFolder")) or _path(item["installPath"])
            plugins[item["id"]] = Installed(item["enabled"] is True, item.get("version"), path)
        return plugins

    @override
    def _read_marketplaces(self) -> dict[str, Path | None]:
        items = self._list("marketplace")
        _check_listed(claude_plugins(self.home) / "known_marketplaces.json", None, {item["name"] for item in items})
        self._folders = {item["name"]: _path(item.get("installLocation")) for item in items}
        return {item["name"]: _path(item.get("path")) if item.get("source") == "directory" else None for item in items}

    @override
    def register(self, name: str, locator: str) -> None:
        if name in self.marketplaces and not locator.startswith("/"):
            # Claude Code refuses this. A removal deletes data, so a person must decide.
            raise ContentError(
                f"Claude Code cannot move a registered marketplace to {locator}. To replace it, and to delete the "
                f"options, secrets, and data of its plugins, run: claude plugin marketplace remove {name}"
            )
        super().register(name, locator)

    def dependencies(self, plugin: str) -> set[str]:
        """Return the plugins that the installed ``plugin`` needs."""
        self.marketplaces  # noqa: B018 - reads the folders
        name, _, marketplace = plugin.rpartition("@")
        installed, folder = self.plugins.get(plugin), self._folders.get(marketplace)
        tables = [read_table(installed.path / ".claude-plugin/plugin.json")] if installed and installed.path else []
        index = read_table(folder / ".claude-plugin/marketplace.json") if folder else {}
        entries = index.get("plugins")
        tables.extend(
            entry
            for entry in (entries if isinstance(entries, list) else [])
            if isinstance(entry, dict) and entry.get("name") == name
        )
        return dependency_names(tables, marketplace)

    def refresh(self, name: str) -> None:
        self.change("marketplace", "update", name)

    def install(self, plugin: str) -> None:
        self.change("install", plugin, "--scope", "user")
        if not self.dry_run and plugin in self.plugins and not self.plugins[plugin].enabled:
            self.change("enable", plugin, "--scope", "user")

    def update(self, plugin: str) -> None:
        self.change("update", plugin, "--scope", "user")

    def uninstall(self, plugin: str) -> None:
        self.change("uninstall", plugin, "--scope", "user")


class Codex(Cli):
    name = "codex"
    # Codex refuses a second path. It keeps the enabled state of the plugins in its configuration.
    removes_marketplace_first = True

    @override
    def _read_plugins(self) -> dict[str, Installed]:
        return {
            item["pluginId"]: Installed(
                item["enabled"] is True, item.get("version"), _path((item.get("source") or {}).get("path"))
            )
            for item in self._list()["installed"]
            if item["installed"] is True
        }

    @override
    def _read_marketplaces(self) -> dict[str, Path | None]:
        marketplaces = {}
        for item in self._list("marketplace")["marketplaces"]:
            source = item.get("marketplaceSource") or {}
            if not source:
                # The name depends on the login, such as openai-curated. No command can remove it.
                self.built_in.add(item["name"])
            marketplaces[item["name"]] = _path(source.get("source")) if source.get("sourceType") == "local" else None
        return marketplaces

    def repair(self, names: Mapping[str, str | None]) -> None:
        """Remove registrations whose folder has no manifest. One of them makes each list command fail."""
        try:
            self.marketplaces  # noqa: B018 - reading raises
        except ContentError as error:
            suffix = ": marketplace root does not contain a supported manifest"
            broken = [
                name
                for name in sorted(names)
                if any(line.startswith(f"- `{name}` at ") and line.endswith(suffix) for line in str(error).splitlines())
            ]
            if not broken:
                raise
            for name in broken:
                self.change("marketplace", "remove", name)
                locator = names[name]
                if locator is not None:
                    self.change("marketplace", "add", locator)
            if self.dry_run:
                raise ContentError(
                    f"no list is available until apply repairs {', '.join(broken)}, so this plan omits other changes"
                ) from error

    def refresh(self, name: str) -> None:
        self.change("marketplace", "upgrade", name)

    def install(self, plugin: str) -> None:
        """Install a plugin, or replace its copy. This also enables it."""
        self.change("add", plugin)

    update = install

    def uninstall(self, plugin: str) -> None:
        self.change("remove", plugin)

    def copy(self, plugin: str) -> Path | None:
        """Return the installed copy. The plugin list has only the source."""
        installed = self.plugins.get(plugin)
        if installed is None or installed.version is None:
            return None
        return codex_cache(self.home, plugin) / installed.version


class Antigravity(Cli):
    name = "antigravity"

    @property
    @override
    def command(self) -> str:
        return "agy"

    @override
    def _read_plugins(self) -> dict[str, Installed]:
        """Return the plugins by name. Antigravity does not report a marketplace."""
        return {
            item["name"]: Installed(item.get("enabled") is not False, item.get("version"), Path(item["path"]))
            for item in self._list()
        }


def dependency_names(tables: Iterable[Mapping[str, Any]], marketplace: str) -> set[str]:
    """Return the dependencies in plugin manifests and marketplace entries, as ``<plugin>@<marketplace>``."""
    names = set()
    for table in tables:
        items = table.get("dependencies")
        for item in items if isinstance(items, list) else []:
            entry = item if isinstance(item, dict) else {"name": item}
            other = entry.get("name")
            if isinstance(other, str):
                names.add(other if "@" in other else f"{other}@{entry.get('marketplace') or marketplace}")
    return names


def claude_plugins(home: Path) -> Path:
    """Return the folder with the plugin records of Claude Code."""
    return Path(host_environment(home).get("CLAUDE_CONFIG_DIR") or home / ".claude", "plugins")


def codex_cache(home: Path, plugin: str) -> Path:
    """Return the folder that holds one folder for each installed version."""
    root = host_environment(home).get("CODEX_HOME") or str(home / ".codex")
    name, _, marketplace = plugin.rpartition("@")
    return Path(root, "plugins/cache", marketplace, name)


def _follow(tree: Mapping[str, Entry], root: str) -> Tree:
    """Return a folder with each link replaced by its target."""
    children: dict[str, list[str]] = {}
    for path in tree:
        parent, _, name = path.rpartition("/")
        children.setdefault(parent or ".", []).append(name)
    result: Tree = {}

    def add(real: str, prefix: str, parents: tuple[str, ...]) -> None:
        if real in parents:
            raise ContentError(f"link loop at {prefix!r}")
        for name in children.get(real, []):
            target = resolve(tree, name if real == "." else f"{real}/{name}")
            content = tree.get(target, Directory() if target == "." else None)
            if content is None:
                raise ContentError(f"link {prefix + name!r} has no target")
            result[prefix + name] = content
            if isinstance(content, Directory):
                add(target, f"{prefix}{name}/", (*parents, real))

    add(resolve(tree, root), "", ())
    return result


def as_copied(tree: Mapping[str, Entry], root: str, host: str) -> Tree:
    """Return one plugin folder of a tree as ``host`` copies it.

    Observed with Claude Code 2.1.355, codex-cli 0.178.0, and agy 1.6.2: Codex skips links, and
    Antigravity follows them.
    """
    if host == "antigravity":
        return _follow(tree, root)
    root = resolve(tree, root)
    prefix = 0 if root == "." else len(root) + 1
    return {
        path[prefix:]: entry
        for path, entry in tree.items()
        if path != root and is_within(path, root) and not (host == "codex" and isinstance(entry, Link))
    }


def copy_digest(copy: Path, package: Mapping[str, Entry]) -> str | None:
    """Return the digest of an installed copy without the files that its host or Python added."""
    if copy.is_symlink() or not copy.is_dir():
        return None
    try:
        tree = read_tree(copy)
    except (ContentError, OSError):
        return None
    return digest(
        {
            path: entry
            for path, entry in tree.items()
            if path in package or not (path.split("/")[0] in _HOST_FILES or "__pycache__" in path.split("/"))
        }
    )
