"""Make each host hold the declared marketplaces and plugins, and remove the others."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Mapping, NamedTuple, Sequence

from ai_content._compat import override
from ai_content.hosts import (
    Antigravity,
    Claude,
    Codex,
    HostUnavailableError,
    as_copied,
    claude_plugins,
    codex_cache,
    copy_digest,
    dependency_names,
    read_table,
)
from ai_content.marketplace import read_json
from ai_content.migrate import old_paths, seed
from ai_content.publish import publish, recover, remove
from ai_content.state import Item, State, checked_path
from ai_content.tree import ContentError, File, Tree, digest, read_tree

if TYPE_CHECKING:
    from ai_content.desired import Desired, Marketplace, Plugin
    from ai_content.pieces import FolderCopy

_CURSOR_FOLDER = ".cursor/plugins"
_MANIFESTS = {"antigravity": "plugin.json", "cursor": ".cursor-plugin/plugin.json"}


@dataclass
class Result:
    actions: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


class _Packages:
    """The built trees. A plan reads them from a temporary folder."""

    def __init__(self, built: Path) -> None:
        self._built = built
        self._trees: dict[str, Tree] = {}

    def tree(self, host: str, marketplace: str) -> Tree:
        key = f"{host}/{marketplace}"
        if key not in self._trees:
            self._trees[key] = read_tree(self._built / key)
        return self._trees[key]

    def plugin(self, host: str, marketplace: str, path: str) -> Tree:
        return as_copied(self.tree(host, marketplace), path, host)


class _Converge:
    """State that is common to the work on one host."""

    def __init__(
        self,
        host: str,
        marketplaces: Sequence[Marketplace],
        desired: Desired,
        state: State,
        packages: _Packages,
        result: Result,
    ) -> None:
        self.host = host
        self.marketplaces = marketplaces
        self.desired = desired
        self.state = state
        self.packages = packages
        self.result = result
        # marketplace -> source, to find the source of an item that has no record
        self.sources = {marketplace.name: marketplace.source for marketplace in marketplaces}
        # Marketplaces that a failure or an absent registration blocks in this run.
        self.blocked: set[str] = set()
        # Plugins that were not delivered. An owned item with the same name can be the old one of a rename.
        self.failed: set[str] = set()

    def note(self, text: str) -> None:
        self.result.notes.append(f"{self.host}: {text}")

    def error(self, item: str, error: Exception) -> None:
        self.result.errors.append(f"{self.host}: {item}: {error}")

    def record(self, item: Item) -> Mapping[str, Any]:
        return self.state.items.get(item, {})

    def claim(self, marketplace: Marketplace, plugin: str = "", **fields: Any) -> None:
        self.state.claim(
            Item(self.host, marketplace.name, plugin), source=marketplace.source, pins=marketplace.pins, **fields
        )

    def is_held(self, item: Item) -> bool:
        """Return True for an item that a person manages, or whose source failed."""
        source = (
            self.record(item).get("source")
            or self.sources.get(item.marketplace)
            or self.state.trees.get(f"{item.host}/{item.marketplace}")
        )
        return (
            item.marketplace in self.desired.held_marketplaces
            or item.marketplace in self.blocked
            or source in self.desired.held_sources
            or (source, item.plugin) in self.desired.ignored
            or (f"ai.marketplaces.{item.marketplace}", item.plugin) in self.desired.ignored
        )

    def is_ignored(self, marketplace: Marketplace, plugin: Plugin) -> bool:
        return (marketplace.source, plugin.name) in self.desired.ignored

    def may_remove(self, item: Item) -> bool:
        """Return False, with a note, when an item must stay until a later run."""
        # An undeclared item can come from the failed source, also under a new name.
        if self.desired.errors:
            self.note(f"{item.id} is not declared. It stays until each source builds")
            return False
        if item.plugin in self.failed and self.state.owns(item):
            self.note(f"{item.id} is not declared. It stays until {item.plugin} is installed from its new marketplace")
            return False
        return True

    def stale(self, wanted: set[Item]) -> list[Item]:
        return sorted(item for item in self.state.items if item.host == self.host and item not in wanted)


class _CliConverge(_Converge):
    """Claude Code and Codex, which have marketplaces."""

    def __init__(self, cli: Claude | Codex, output: Path, refresh: bool, *arguments: Any) -> None:
        super().__init__(cli.name, *arguments)
        self.cli = cli
        self.output = output
        self.refresh = refresh
        self.refreshed: set[str] = set()

    def run(self) -> None:
        if isinstance(self.cli, Codex):
            self._repair(self.cli)
        # Read both lists first. Nothing changes on a host when one is not readable.
        self.cli.marketplaces, self.cli.plugins  # noqa: B018 - reading raises
        for marketplace in self.marketplaces:
            try:
                self._marketplace(marketplace)
            except ContentError as error:  # noqa: PERF203 - one failure must not stop the others
                self._block(marketplace)
                self.error(marketplace.name, error)
        for marketplace in self.marketplaces:
            for plugin in marketplace.plugins:
                if marketplace.name in self.blocked or self.is_ignored(marketplace, plugin):
                    continue
                try:
                    self._plugin(marketplace, plugin)
                except (ContentError, OSError) as error:
                    self.failed.add(plugin.name)
                    self.error(f"{plugin.name}@{marketplace.name}", error)
        if self.desired.empty:
            self.note("the catalog is empty, so nothing is removed")
        else:
            self._remove()

    @override
    def is_held(self, item: Item) -> bool:
        return item.marketplace in self.cli.built_in or super().is_held(item)

    def _block(self, marketplace: Marketplace) -> None:
        self.blocked.add(marketplace.name)
        self.failed.update(plugin.name for plugin in marketplace.plugins)

    def _locator(self, marketplace: Marketplace) -> str:
        if marketplace.source_type is None:
            return str(self.output / self.host / marketplace.name)
        return marketplace.locator

    def _repair(self, cli: Codex) -> None:
        names: dict[str, str | None] = {
            item.marketplace: None
            for item in self.state.items
            if item.host == self.host and not item.plugin and not self.is_held(item)
        }
        names.update(
            (marketplace.name, self._locator(marketplace))
            for marketplace in self.marketplaces
            if marketplace.source_type is None
        )
        cli.repair(names)

    def _marketplace(self, marketplace: Marketplace) -> None:
        name, registered = marketplace.name, marketplace.name in self.cli.marketplaces
        if marketplace.source_type == "host-provided":
            # A wrapper of the host owns the registration.
            if not registered:
                self._block(marketplace)
                self.note(f"host-provided marketplace {name} is not available")
            return
        locator = self._locator(marketplace)
        current = self.cli.marketplaces.get(name)
        if current is not None:
            moved = current.resolve() != Path(locator).resolve()
        else:
            # A host does not report a remote source in the form of the catalog, so compare with the record.
            recorded = self.record(Item(self.host, name)).get("locator", locator)
            moved = marketplace.source_type is None or recorded != locator
        if not registered or moved:
            self._register(name, locator, None if current is None else str(current))
            self.refreshed.add(name)
        elif self.refresh and marketplace.source_type is not None:
            self.cli.refresh(name)
            self.refreshed.add(name)
        self.claim(marketplace, locator=locator)

    def _register(self, name: str, locator: str, current: str | None) -> None:
        previous = current or self.record(Item(self.host, name)).get("locator")
        registered = name in self.cli.marketplaces
        try:
            self.cli.register(name, locator)
            self._check(name in self.cli.marketplaces, f"{name} is not registered after the command")
        except ContentError:
            # Codex removes the old registration first.
            if registered and previous is not None and name not in self.cli.marketplaces:
                self.cli.change("marketplace", "add", previous)
            raise

    def _check(self, condition: bool, message: str) -> None:
        if not condition and not self.cli.dry_run:
            raise ContentError(message)

    def _plugin(self, marketplace: Marketplace, plugin: Plugin) -> None:
        item = Item(self.host, marketplace.name, plugin.name)
        package: Tree | None = None
        if marketplace.source_type is None:
            package = self.packages.plugin(self.host, marketplace.name, plugin.path)
        content = None if package is None else digest(package)
        path = None if package is None else plugin.path
        record, current = self.record(item), self.cli.plugins.get(item.id)
        if current is None:
            self.cli.install(item.id)
            self._check(item.id in self.cli.plugins, "the plugin is not installed after the command")
            self._check_copy(item, package)
        elif not current.enabled:
            self.note(f"{item.id} is disabled, and stays disabled")
            if isinstance(self.cli, Codex) and package is not None:
                # An update would enable the plugin. The copy is updated after you enable it.
                copy = self.cli.copy(item.id)
                content = copy_digest(copy, package) if copy else None
            self.claim(marketplace, plugin.name, digest=content, disabled=True, path=path)
            return
        elif package is None:
            if marketplace.name in self.refreshed:
                self._refresh(item)
        elif isinstance(self.cli, Codex):
            copy = self.cli.copy(item.id)
            installed = copy_digest(copy, package) if copy else None
            if installed != content:
                if record.get("digest") not in (None, installed):
                    self.note(f"{item.id} was changed after the installation, and is replaced")
                self.cli.install(item.id)
                self._check_copy(item, package)
        elif record.get("digest") not in (None, content):
            self.cli.note(f"claude reads new content of {item.id} in place")
        self.claim(marketplace, plugin.name, digest=content, path=path)

    def _check_copy(self, item: Item, package: Tree | None) -> None:
        if self.cli.dry_run or package is None or not isinstance(self.cli, Codex):
            return
        copy = self.cli.copy(item.id)
        if copy is None or copy_digest(copy, package) != digest(package):
            raise ContentError(f"the installed copy {copy} differs from the package")

    def _refresh(self, item: Item) -> None:
        if isinstance(self.cli, Codex):
            current = self.cli.plugins[item.id]
            source = current.path
            if source is None or not source.is_dir():
                self.note(f"{item.id} is not updated, because Codex reports no source folder")
                return
            package = as_copied(read_tree(source), ".", self.host)
            copy = self.cli.copy(item.id)
            if copy is not None and copy_digest(copy, package) == digest(package):
                return
        self.cli.update(item.id)

    def _remove(self) -> None:
        wanted = {
            Item(self.host, marketplace.name, name)
            for marketplace in self.marketplaces
            for name in ("", *(plugin.name for plugin in marketplace.plugins))
        }
        host_provided = {item.name for item in self.marketplaces if item.source_type == "host-provided"}
        present = {Item(self.host, *reversed(name.rpartition("@")[::2])) for name in self.cli.plugins}
        kept = {item for item in present if item in wanted or self.is_held(item)}
        undeclared = present - kept
        # A plan does not install, so the declared plugins can be absent.
        needed = self._dependencies(kept | {item for item in wanted if item.plugin})
        for item in sorted(undeclared):
            if item.id in needed:
                self.note(f"{item.id} is not declared. It stays because a declared plugin needs it")
            elif item.marketplace in host_provided and not self.state.owns(item):
                self.note(f"{item.id} is not declared. It stays because the host provides its marketplace")
            elif self.may_remove(item):
                try:
                    self.cli.uninstall(item.id)
                    self._check(item.id not in self.cli.plugins, "the plugin is still installed after the command")
                except ContentError as error:
                    self.error(item.id, error)
                else:
                    self.state.drop(item)
                    continue
            kept.add(item)

        self._remove_marketplaces(wanted, kept)
        self._drop_absent(wanted, kept | undeclared)

    def _remove_marketplaces(self, wanted: set[Item], kept: set[Item]) -> None:
        in_use = {item.marketplace for item in kept}
        if isinstance(self.cli, Claude):
            in_use |= self.cli.project_marketplaces
        for name in sorted(self.cli.marketplaces):
            item = Item(self.host, name)
            if item in wanted or self.is_held(item) or not self.may_remove(item):
                continue
            if name in in_use:
                self.note(f"marketplace {name} is not declared. It stays because an installed plugin uses it")
                continue
            try:
                self.cli.change("marketplace", "remove", name)
                self._check(name not in self.cli.marketplaces, "the marketplace is still registered after the command")
            except ContentError as error:
                self.error(name, error)
            else:
                self.state.drop(item)

    def _drop_absent(self, wanted: set[Item], present: set[Item]) -> None:
        """Forget the undeclared items that the host no longer has."""
        for item in self.stale(wanted):
            listed = item in present or (not item.plugin and item.marketplace in self.cli.marketplaces)
            if listed or self.is_held(item) or self.desired.errors or item.plugin in self.failed:
                continue
            if item.plugin and isinstance(self.cli, Codex):
                # Codex does not list a plugin whose marketplace is absent, but keeps its configuration.
                try:
                    self.cli.uninstall(item.id)
                except ContentError as error:
                    self.error(item.id, error)
                    continue
            self.state.drop(item)

    def _dependencies(self, kept: set[Item]) -> set[str]:
        """Return the plugins that ``kept`` needs, also through other plugins."""
        needed: set[str] = set()
        if not isinstance(self.cli, Claude):
            return needed
        pending = [item.id for item in kept]
        while pending:
            plugin = pending.pop()
            tables = self._built_tables(plugin)
            if tables is None:
                new = self.cli.dependencies(plugin) - needed
            else:
                new = dependency_names(tables, plugin.rpartition("@")[2]) - needed
            needed |= new
            pending.extend(new)
        return needed

    def _built_tables(self, plugin: str) -> list[Mapping[str, Any]] | None:
        """Return the manifest and the index entry of a plugin that this run built. A plan installs nothing."""
        name, _, marketplace = plugin.rpartition("@")
        paths = [
            item.path
            for market in self.marketplaces
            if market.name == marketplace and market.source_type is None
            for item in market.plugins
            if item.name == name
        ]
        if not paths:
            return None
        manifest = read_json(self.packages.plugin(self.host, marketplace, paths[0]), ".claude-plugin/plugin.json")
        index = read_json(self.packages.tree(self.host, marketplace), ".claude-plugin/marketplace.json") or {}
        return [manifest or {}, *(entry for entry in index.get("plugins", []) if entry.get("name") == name)]


class _Delivery(NamedTuple):
    name: str
    folder: str  # below the trees of the host
    package: Tree


class _CopyConverge(_Converge):
    """Antigravity and Cursor, which read plugin folders by name and have no marketplaces."""

    def __init__(self, home: Path, dry_run: bool, *arguments: Any) -> None:
        super().__init__(*arguments)
        self.home = home
        self.dry_run = dry_run

    def present(self) -> Mapping[str, Path]:
        raise NotImplementedError

    def deliver(self, item: _Delivery) -> None:
        raise NotImplementedError

    def delete(self, name: str) -> None:
        raise NotImplementedError

    def run(self) -> None:
        present = dict(self.present())
        names: dict[str, Item] = {}
        for marketplace in self.marketplaces:
            for plugin in marketplace.plugins:
                item = Item(self.host, marketplace.name, plugin.name)
                if self.is_ignored(marketplace, plugin):
                    continue
                try:
                    if plugin.name in names:
                        raise ContentError(f"{names[plugin.name].id} has the same name")
                    names[plugin.name] = item
                    self._plugin(marketplace, plugin, item, present.get(plugin.name))
                except (ContentError, OSError) as error:
                    self.failed.add(plugin.name)
                    self.error(item.id, error)
        if self.desired.empty:
            return
        wanted = set(names.values())
        for item in self.stale(wanted):
            if self.is_held(item) or not self.may_remove(item):
                continue
            try:
                # A different marketplace can now deliver the same name, or have a record of it.
                if item.plugin in present and item.plugin not in names and len(self._records(item.plugin)) == 1:
                    self.delete(item.plugin)
                    del present[item.plugin]
            except (ContentError, OSError) as error:
                self.error(item.id, error)
            else:
                self.state.drop(item)
        owned = {item.plugin for item in self.state.items if item.host == self.host}
        for name in sorted(set(present) - owned - set(names)):
            if not any(plugin == name for _, plugin in self.desired.ignored):
                self.note(f"{name} is not managed, and stays")

    def _records(self, name: str) -> dict[Item, Mapping[str, Any]]:
        return {item: record for item, record in self.state.items.items() if item[::2] == (self.host, name)}

    def _plugin(self, marketplace: Marketplace, plugin: Plugin, item: Item, copy: Path | None) -> None:
        records = self._records(plugin.name)
        for other in records:
            if other != item and self.is_held(other):
                raise ContentError(f"{other.id} has the same name, and is not changed")
        package = self.packages.plugin(self.host, marketplace.name, plugin.path)
        manifest = _MANIFESTS[self.host]
        if not isinstance(package.get(manifest), File):
            raise ContentError(f"the package has no {manifest}")
        content = digest(package)
        installed = None if copy is None else copy_digest(copy, package)
        if copy is not None and installed != content:
            if not records:
                self.note(f"{plugin.name} is not managed and has different content, and stays")
                return
            if any(record.get("pending") for record in records.values()):
                self.note(f"{item.id} has different content after an installation that did not finish, and is replaced")
            digests = [record["digest"] for record in records.values() if record.get("digest")]
            if digests and installed not in digests:
                self.note(f"{item.id} was changed after the installation, and is replaced")
        if installed != content:
            if item not in records:
                # Record the item first. A copy that an interruption leaves without a record is never updated.
                self.claim(marketplace, plugin.name, path=plugin.path, pending=True)
            self.deliver(_Delivery(plugin.name, f"{marketplace.name}/{plugin.path}", package))
            if not self.dry_run:
                fresh = self.present().get(plugin.name)
                if fresh is None or copy_digest(fresh, package) != content:
                    raise ContentError("the installed copy differs from the package")
        self.claim(marketplace, plugin.name, digest=content, path=plugin.path)


class _AntigravityConverge(_CopyConverge):
    def __init__(self, cli: Antigravity, output: Path, *arguments: Any) -> None:
        super().__init__(cli.home, cli.dry_run, cli.name, *arguments)
        self.cli = cli
        self.output = output

    @override
    def present(self) -> Mapping[str, Path]:
        return {name: plugin.path for name, plugin in self.cli.plugins.items() if plugin.path is not None}

    @override
    def deliver(self, item: _Delivery) -> None:
        # An installation over the copy keeps a disabled plugin disabled.
        self.cli.change("install", str(self.output / self.host / item.folder))

    @override
    def delete(self, name: str) -> None:
        self.cli.change("uninstall", name)


class _CursorConverge(_CopyConverge):
    def __init__(self, home: Path, dry_run: bool, result: Result, *arguments: Any) -> None:
        super().__init__(home, dry_run, "cursor", *arguments, result)
        self.folder = checked_path(home, _CURSOR_FOLDER)
        self.local = checked_path(home, f"{_CURSOR_FOLDER}/local")

    @override
    def run(self) -> None:
        if not self.dry_run and self.folder.is_dir():
            recover(self.folder)
        super().run()

    @override
    def present(self) -> Mapping[str, Path]:
        if not self.local.is_dir():
            return {}
        return {path.name: path for path in self.local.iterdir() if not path.name.startswith(".")}

    @override
    def deliver(self, item: _Delivery) -> None:
        self.result.actions.append(f"copy {item.name} to {self.local / item.name}")
        if not self.dry_run:
            self.folder.mkdir(parents=True, exist_ok=True)
            publish(item.package, self.folder, f"local/{item.name}")

    @override
    def delete(self, name: str) -> None:
        self.result.actions.append(f"delete {self.local / name}")
        if not self.dry_run:
            remove(self.local / name)


def _split_folder(path: str) -> tuple[str, str]:
    """Return the configuration folder of the host, and the path below it."""
    parts = path.split("/")
    return "/".join(parts[:-2]), "/".join(parts[-2:])


def _deliver_folder(home: Path, copy: FolderCopy, state: State, result: Result, dry_run: bool) -> None:
    target = checked_path(home, copy.path)
    root, below = _split_folder(copy.path)
    if not dry_run and (home / root).is_dir():
        recover(home / root)
    record, content = state.folders.get(copy.path), digest(copy.tree)
    installed = copy_digest(target, copy.tree)
    if installed != content:
        if record is None and target.exists():
            result.notes.append(
                f"{copy.host}: {target} is not managed and has different content, and stays. "
                "To get the declared content, delete it and apply again"
            )
            return
        if record is not None and target.exists() and installed != record.get("digest") and not record.get("pending"):
            result.notes.append(f"{copy.host}: {target} was changed after the installation, and is replaced")
        result.actions.append(f"copy {copy.source} to {target}")
        if dry_run:
            return
        if record is None:
            # An interrupted copy without a record would look like a folder that is not managed.
            state.folders[copy.path] = {"host": copy.host, "source": copy.source, "pending": True}
            state.save()
        (home / root).mkdir(parents=True, exist_ok=True)
        publish(copy.tree, home / root, below)
    state.folders[copy.path] = {"host": copy.host, "source": copy.source, "pins": copy.pins, "digest": content}
    state.save()


def _converge_folders(
    home: Path, desired: Desired, state: State, skip_hosts: Sequence[str], result: Result, dry_run: bool
) -> None:
    """Deliver the direct skills and the agents, and delete the owned ones that are not declared."""
    wanted = set()
    for copy in desired.folders:
        wanted.add(copy.path)
        if copy.host in skip_hosts:
            continue
        try:
            _deliver_folder(home, copy, state, result, dry_run)
        except (ContentError, OSError) as error:
            result.errors.append(f"{copy.host}: {copy.path}: {error}")
    if desired.empty:
        return
    for path, record in sorted(state.folders.items()):
        if path in wanted or record.get("host") in skip_hosts or record.get("source") in desired.held_sources:
            continue
        if desired.errors:
            result.notes.append(f"{record.get('host')}: {path} is not declared. It stays until each source builds")
            continue
        try:
            target = checked_path(home, path)
            if target.exists():
                if copy_digest(target, {}) != record.get("digest") and not record.get("pending"):
                    result.notes.append(f"{record.get('host')}: {target} was changed after the installation")
                result.actions.append(f"delete {target}")
            if not dry_run:
                remove(target)
                del state.folders[path]
                state.save()
        except (ContentError, OSError) as error:
            result.errors.append(f"{record.get('host')}: {path}: {error}")


def _delete_trees(
    output: Path,
    desired: Desired,
    state: State,
    finished: set[str],
    registered: set[str],
    result: Result,
    dry_run: bool,
) -> None:
    """Delete the built trees that no host uses. A tree stays while a host can have it registered."""
    declared = {f"{host}/{item.name}": item.source_type for host, items in desired.hosts.items() for item in items}
    for folder in sorted(output.glob("[!.]*/[!.]*")):
        path = folder.relative_to(output).as_posix()
        host, name = path.split("/")
        owner = state.trees.get(path)
        if path in declared:
            used = declared[path] is None  # A host does not read the tree of a marketplace that it downloads.
        else:
            used = any(item.host == host and item.marketplace == name for item in state.items)
        held = name in desired.held_marketplaces or owner in desired.held_sources or path in registered
        if used or held or desired.errors or host not in finished:
            continue
        result.actions.append(f"delete {folder}")
        if not dry_run:
            remove(folder)
            state.trees.pop(path, None)
            state.save()


def _delete_old_files(
    home: Path, state: State, folders: Sequence[Path], finished: set[str], result: Result, dry_run: bool
) -> None:
    """TEMPORARY: delete the trees and the state of the earlier bridge, when no host needs them."""
    if any(item.host in ("claude", "codex") and item.host not in finished for item in state.items):
        return
    for path in old_paths(home, folders, finished):
        result.actions.append(f"delete {path}")
        if dry_run:
            continue
        try:
            remove(path)
            if path.parent.name == "agent-plugins" and not any(path.parent.iterdir()):
                path.parent.rmdir()
        except OSError as error:
            result.errors.append(f"{path}: {error}")


def _mark_ignored(desired: Desired, state: State) -> None:
    """Record which items ``verify`` must not check."""
    for path, record in state.folders.items():
        rest = {key: value for key, value in record.items() if key != "ignored"}
        state.folders[path] = {**rest, "ignored": True} if record.get("source") in desired.ignored_sources else rest
    for item, record in state.items.items():
        source = record.get("source", "")
        ignored = (
            item.marketplace in desired.ignored_marketplaces
            or source in desired.ignored_sources
            or (source, item.plugin) in desired.ignored
            or (f"ai.marketplaces.{item.marketplace}", item.plugin) in desired.ignored
        )
        rest = {key: value for key, value in record.items() if key != "ignored"}
        state.items[item] = {**rest, "ignored": True} if ignored else rest


def converge(
    desired: Desired,
    *,
    home: Path,
    built: Path,
    output: Path,
    dry_run: bool = False,
    refresh: bool = False,
    skip_hosts: Sequence[str] = (),
) -> Result:
    """Install, update, and remove. One item that fails does not stop the others.

    ``built`` has the trees of this run. It differs from ``output``, which the hosts read, in a plan.
    """
    result = Result(errors=[f"{name}: {message}" for name, message in sorted(desired.errors.items())])
    state = State(home, read_only=dry_run)
    seed(state, home)
    _mark_ignored(desired, state)
    packages = _Packages(built)
    for host, items in desired.hosts.items():
        state.trees.update((f"{host}/{item.name}", item.source) for item in items if item.source_type is None)
    state.save()
    finished: set[str] = set()
    registered: set[str] = set()
    folders: list[Path] = []
    for host, items in desired.hosts.items():
        if host in skip_hosts:
            continue
        common = (items, desired, state, packages)
        cli: Claude | Codex | Antigravity | None = None
        try:
            if host == "cursor":
                _CursorConverge(home, dry_run, result, *common).run()
            elif host == "antigravity":
                cli = Antigravity(home, dry_run=dry_run)
                _AntigravityConverge(cli, output, *common, result).run()
            else:
                cli = (Claude if host == "claude" else Codex)(home, dry_run=dry_run)
                work = _CliConverge(cli, output, refresh, *common, result)
                work.run()
                # A plan shows the state before its changes, so only a marketplace that cannot move stays local.
                local = {
                    name: path
                    for name, path in cli.marketplaces.items()
                    if path is not None and (not dry_run or name in work.blocked)
                }
                registered.update(f"{host}/{name}" for name in local)
                folders.extend(local.values())
            finished.add(host)
        except HostUnavailableError:
            result.notes.append(f"{host}: the command is not installed, so its records stay")
        except (ContentError, OSError) as error:
            result.errors.append(f"{host}: {error}")
        finally:
            if cli is not None:
                result.actions.extend(cli.actions)
    _converge_folders(home, desired, state, skip_hosts, result, dry_run)
    if not desired.empty and not result.errors:
        _delete_old_files(home, state, folders, finished, result, dry_run)
    if not desired.empty:
        _delete_trees(output, desired, state, finished, registered, result, dry_run)
    return result


def _claude_problem(home: Path, output: Path, item: Item) -> str | None:
    folder = claude_plugins(home)
    marketplace = read_table(folder / "known_marketplaces.json").get(item.marketplace)
    location = marketplace.get("installLocation") if isinstance(marketplace, dict) else None
    expected = output / item.host / item.marketplace
    if not isinstance(location, str) or Path(location).resolve() != expected.resolve():
        return f"the registered marketplace path is {location}, not {expected}"
    plugins = read_table(folder / "installed_plugins.json").get("plugins")
    scopes = plugins.get(item.id) if isinstance(plugins, dict) else None
    if not any(entry.get("scope") == "user" for entry in scopes or []):
        return "the plugin is not installed"
    return None


def _copy_path(home: Path, item: Item) -> Path | None:
    if item.host == "antigravity":
        return home / ".gemini/config/plugins" / item.plugin
    if item.host == "cursor":
        return home / _CURSOR_FOLDER / "local" / item.plugin
    cache = codex_cache(home, item.id)
    versions = [path for path in cache.iterdir() if path.is_dir()] if cache.is_dir() else []
    return versions[0] if len(versions) == 1 else None


def _problem(home: Path, output: Path, item: Item, record: Mapping[str, Any]) -> str | None:
    try:
        package = as_copied(read_tree(output / item.host / item.marketplace), record["path"], item.host)
    except (ContentError, OSError) as error:
        return f"the built tree is not readable: {error}"
    waits = item.host == "codex" and record.get("disabled") is True
    if digest(package) != record.get("digest") and not waits:
        return "the built tree changed after the last apply"
    if item.host == "claude":
        return _claude_problem(home, output, item)
    copy = _copy_path(home, item)
    installed = None if copy is None else copy_digest(copy, package)
    if installed is None:
        return "the installed copy is missing"
    if installed != record.get("digest"):
        return "the installed copy changed after the last apply"
    return None


def _folder_problem(home: Path, path: str, record: Mapping[str, Any]) -> str | None:
    try:
        installed = copy_digest(checked_path(home, path), {})
    except ContentError as error:
        return str(error)
    if record.get("pending"):
        return "the last apply did not finish the copy"
    if installed is None:
        return "the folder is missing or not readable"
    return None if installed == record.get("digest") else "the content changed after the last apply"


def verify(home: Path, output: Path) -> Result:
    """Compare the records with the built trees and the installed copies. This only reads files."""
    result = Result()
    state = State(home, read_only=True)
    for item, record in sorted(state.items.items(), key=lambda pair: pair[0]):
        if not item.plugin or record.get("ignored"):
            continue
        name = f"{item.host}/{item.id}"
        if record.get("path") is None:
            result.notes.append(f"{name}: not verified, because the host downloads it")
            continue
        problem = _problem(home, output, item, record)
        if problem is None:
            pins = record.get("pins") or {}
            source = f" {pins['repo']}@{pins['ref']}" if pins else ""
            result.actions.append(f"{name}: ok{source}")
        else:
            result.errors.append(f"{name}: {problem}")
    for path, record in sorted(state.folders.items()):
        if record.get("ignored"):
            continue
        problem = _folder_problem(home, path, record)
        if problem is None:
            pins = record.get("pins") or {}
            source = f" {pins['repo']}@{pins['ref']}" if pins else ""
            result.actions.append(f"{path}: ok{source}")
        else:
            result.errors.append(f"{path}: {problem}")
    if not state.items and not state.folders:
        result.errors.append("no records found. Run chezmoi apply")
    return result
