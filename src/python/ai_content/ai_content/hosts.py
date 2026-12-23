"""Install and remove plugins through the command line of each host."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING, Any, Sequence

from ai_content._compat import override
from ai_content.tree import ContentError, digest, subtree

if TYPE_CHECKING:
    from ai_content.catalog import Catalog
    from ai_content.marketplace import HostPackage
    from ai_content.state import State

_TIMEOUT = 600  # A host can clone a marketplace.
# Claude Code uses these marketplace names for plugins that do not come from a marketplace.
_NO_MARKETPLACE = ("builtin", "claude-plugin-test", "inline", "skills-dir", "synced")
# The state value of a plugin that apply installs from the list of a preinstalled marketplace.
_LISTED = "listed"


class HostUnavailableError(Exception):
    """Raised when the command of a host is not installed."""


def _environment(home: Path) -> dict[str, str]:
    """Return an environment that keeps a host inside ``home``."""
    environment = {**os.environ, "HOME": str(home)}
    if home.resolve() != Path.home().resolve():
        # These point to the configuration of the real home.
        for name in ("CLAUDE_CONFIG_DIR", "CODEX_HOME"):
            environment.pop(name, None)
    return environment


def _path(value: object) -> Path | None:
    return Path(value).resolve() if isinstance(value, str) and value.startswith("/") else None


class Host:
    """The command of one host. A dry run prints each change and does not make it."""

    name = ""
    command = ""

    def __init__(
        self, home: Path, output: Path, state: State, catalog: Catalog, *, dry_run: bool = False, refresh: bool = False
    ) -> None:
        self.home, self.output, self.state, self.catalog = home, output, state, catalog
        self.dry_run, self.refresh = dry_run, refresh
        self.plugins: dict[str, bool] = {}  # installed plugin -> enabled
        self.in_use: set[str] = set()  # marketplaces that a project uses

    def call(self, *arguments: str) -> str:
        environment = _environment(self.home)
        command = shutil.which(self.command, path=environment.get("PATH"))
        if command is None:
            raise HostUnavailableError(self.command)
        text = f"{self.command} plugin {' '.join(arguments)}"
        try:
            result = subprocess.run(
                [command, "plugin", *arguments],
                capture_output=True,
                check=False,
                cwd=self.home,
                encoding="utf-8",
                env=environment,
                errors="replace",
                stdin=subprocess.DEVNULL,
                timeout=_TIMEOUT,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise ContentError(f"{text}: {error}") from error
        if result.returncode:
            raise ContentError(f"{text} failed: {result.stderr.strip() or result.stdout.strip()}")
        return result.stdout

    def change(self, *arguments: str) -> None:
        print(f"{self.command} plugin {' '.join(arguments)}", flush=True)
        if not self.dry_run:
            self.call(*arguments)

    def list(self, *arguments: str) -> Any:
        return json.loads(self.call(*arguments, "list", "--json"))

    def converge(self, packages: Sequence[HostPackage]) -> None:
        """Install and remove until the host has the declared plugins. The first failure stops this host."""
        try:
            self.read()
        except (AttributeError, KeyError, TypeError, ValueError) as error:
            raise ContentError(f"{self.command} returned an unknown list: {error!r}") from error
        wanted = self.update(packages)
        for key in [key for key in self.state if key.startswith(f"{self.name}:") and key not in wanted]:
            del self.state[key]

    def read(self) -> None:
        """Read all lists, before the first change."""
        raise NotImplementedError

    def update(self, packages: Sequence[HostPackage]) -> set[str]:
        """Make the changes, and return the keys of the declared items in the state."""
        raise NotImplementedError


class _MarketplaceHost(Host):
    """Claude Code and Codex, which register marketplaces. ``plugins`` has ``<plugin>@<marketplace>`` names."""

    refresh_command = ""
    # Codex refuses a second source for a name. For Claude Code, a removal deletes the options, secrets,
    # and data of the plugins, so never remove first.
    removes_first = False
    # Claude Code reads a local marketplace in place, so new content needs no command.
    runs_copy = False

    def __init__(self, *arguments: Any, **keys: Any) -> None:
        super().__init__(*arguments, **keys)
        self.marketplaces: dict[str, Path | None] = {}  # with the folder of each local one
        self.built_in: set[str] = set()  # marketplaces that the host provides itself

    def install(self, plugin: str) -> None:
        raise NotImplementedError

    def enable(self, plugin: str) -> None:
        raise NotImplementedError

    def upgrade(self, plugin: str) -> None:
        raise NotImplementedError

    def uninstall(self, plugin: str) -> None:
        raise NotImplementedError

    def _register(self, name: str, locator: str, *, downloaded: bool) -> None:
        key = f"{self.name}:{name}"
        # A host does not report a remote source in the form of the catalog, so compare it with the state.
        moved = self.marketplaces.get(name) != _path(locator) or (
            downloaded and self.state.get(key, locator) != locator
        )
        if name not in self.marketplaces or moved:
            if self.removes_first and name in self.marketplaces:
                self.change("marketplace", "remove", name)
            self.change("marketplace", "add", locator)
        elif downloaded and self.refresh:
            self.change("marketplace", self.refresh_command, name)
        self.state[key] = locator

    @override
    def update(self, packages: Sequence[HostPackage]) -> set[str]:
        downloads = [item for item in self.catalog.downloads if self.name in item.plugins]
        locators = {item.marketplace: str(self.output / self.name / item.marketplace) for item in packages}
        for name, locator in locators.items():
            self._register(name, locator, downloaded=False)
        for item in downloads:
            if item.locator:
                self._register(item.name, item.locator, downloaded=True)
        built = {
            f"{plugin.name}@{item.marketplace}": digest(subtree(item.tree, plugin.path))
            for item in packages
            for plugin in item.plugins
        }
        downloaded: dict[str, str] = {}
        for item in downloads:
            if not item.locator and item.name not in {*self.marketplaces, *self.built_in}:
                if item.plugins[self.name]:
                    # Another tool registers a preinstalled marketplace. The next apply installs its plugins.
                    print(f"skip the {self.name} plugins of {item.name}, which is not registered", flush=True)
                continue
            downloaded.update(
                (f"{plugin}@{item.name}", "" if item.locator else _LISTED) for plugin in item.plugins[self.name]
            )
        wanted = {**built, **downloaded}
        for plugin, content in wanted.items():
            key = f"{self.name}:{plugin}"
            changed = self.runs_copy and self.state.get(key) != content
            if plugin not in self.plugins:
                self.install(plugin)
            elif not self.plugins[plugin]:
                self.enable(plugin)
            elif changed or (self.refresh and plugin in downloaded):
                self.upgrade(plugin)
            self.state[key] = content

        names = {*locators, *(item.name for item in downloads)}
        kept = self.catalog.ignored | self.built_in
        installed = set(self.plugins)
        if self.runs_copy:
            # Codex does not list a plugin that its marketplace no longer has, but keeps its configuration.
            owned = (key.partition(":") for key in self.state)
            installed.update(item for host, _, item in owned if host == self.name and "@" in item)
        for plugin in sorted(installed - set(wanted)):
            # In a kept marketplace, remove only a plugin that apply installed from its list.
            if plugin.rpartition("@")[2] not in kept or self.state.get(f"{self.name}:{plugin}") == _LISTED:
                self.uninstall(plugin)
        for name in sorted(set(self.marketplaces) - names - kept - self.in_use):
            self.change("marketplace", "remove", name)
        return {f"{self.name}:{item}" for item in (*names, *wanted)}


class Claude(_MarketplaceHost):
    name = command = "claude"
    refresh_command = "update"

    @override
    def read(self) -> None:
        for item in self.list("marketplace"):
            self.marketplaces[item["name"]] = _path(item.get("path")) if item.get("source") == "directory" else None
        for item in self.list():
            marketplace = item["id"].rpartition("@")[2]
            if marketplace in _NO_MARKETPLACE or "installPath" not in item:
                continue
            if item["scope"] == "user":
                self.plugins[item["id"]] = item["enabled"] is True
            else:
                # The removal of a marketplace also removes the plugins of a project.
                self.in_use.add(marketplace)

    @override
    def install(self, plugin: str) -> None:
        self.change("install", plugin, "--scope", "user")

    @override
    def enable(self, plugin: str) -> None:
        self.change("enable", plugin, "--scope", "user")

    @override
    def upgrade(self, plugin: str) -> None:
        self.change("update", plugin, "--scope", "user")

    @override
    def uninstall(self, plugin: str) -> None:
        self.change("uninstall", plugin, "--scope", "user")


class Codex(_MarketplaceHost):
    name = command = "codex"
    refresh_command = "upgrade"
    removes_first = True
    runs_copy = True

    @override
    def read(self) -> None:
        for item in self.list("marketplace")["marketplaces"]:
            source = item.get("marketplaceSource")
            if not source:
                # The name depends on the login, such as openai-curated. No command can remove it.
                self.built_in.add(item["name"])
                continue
            self.marketplaces[item["name"]] = (
                _path(source.get("source")) if source.get("sourceType") == "local" else None
            )
        self.plugins = {
            item["pluginId"]: item["enabled"] is True for item in self.list()["installed"] if item["installed"] is True
        }

    @override
    def install(self, plugin: str) -> None:
        """Install a plugin, or replace its copy. This also enables it."""
        self.change("add", plugin)

    enable = upgrade = install

    @override
    def uninstall(self, plugin: str) -> None:
        self.change("remove", plugin)


class Antigravity(Host):
    """Antigravity runs a copy of each plugin and does not report a marketplace."""

    name, command = "antigravity", "agy"

    @override
    def read(self) -> None:
        self.plugins = {item["name"]: item.get("enabled") is not False for item in self.list()}

    @override
    def update(self, packages: Sequence[HostPackage]) -> set[str]:
        wanted = set()
        for package in packages:
            for plugin in package.plugins:
                key, content = f"{self.name}:{plugin.name}", digest(subtree(package.tree, plugin.path))
                wanted.add(key)
                if plugin.name not in self.plugins or self.state.get(key) != content:
                    self.change("install", str(self.output / self.name / package.marketplace / plugin.path))
                if not self.plugins.get(plugin.name, True):
                    # An installation over the copy keeps a plugin disabled.
                    self.change("enable", plugin.name)
                self.state[key] = content
        for key in sorted(self.state):
            host, _, name = key.partition(":")
            # Other plugins can belong to a person, because there is no marketplace to declare.
            if host == self.name and key not in wanted and name in self.plugins:
                self.change("uninstall", name)
        return wanted
