"""Make each host hold the declared content, and remove the content that is not declared."""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING, Sequence

from ai_content.hosts import Antigravity, Claude, Codex, Host, HostUnavailableError
from ai_content.migrate import OLD_PATHS
from ai_content.publish import publish, remove
from ai_content.state import checked_path, is_folder, load, save
from ai_content.tree import ContentError

if TYPE_CHECKING:
    from pathlib import Path

    from ai_content.catalog import Catalog
    from ai_content.compiler import Build
    from ai_content.state import State


class _Installer:
    def __init__(self, build: Build, home: Path, output: Path, skip_hosts: Sequence[str], dry_run: bool) -> None:
        self.packages = [package for package in build.packages if package.host not in skip_hosts]
        self.folders = [folder for folder in build.folders if folder.host not in skip_hosts]
        self.home, self.output, self.skip_hosts, self.dry_run = home, output, skip_hosts, dry_run
        self.state: State = load(home)
        self.failed = False

    def say(self, text: str) -> None:
        print(text, flush=True)

    def fail(self, what: str, error: Exception) -> None:
        self.failed = True
        print(f"ai-content: {what}: {error}", file=sys.stderr, flush=True)

    def delete(self, path: Path) -> None:
        self.say(f"delete {path}")
        if not self.dry_run:
            remove(path)

    def write_trees(self) -> None:
        for package in self.packages:
            path = f"{package.host}/{package.marketplace}"
            if publish(package.tree, self.output, path, dry_run=self.dry_run):
                self.say(f"write {self.output / path}")

    def converge_hosts(self, catalog: Catalog, refresh: bool) -> dict[str, set[str]]:
        """Return the undeclared marketplaces that stay, for each host that had no failure."""
        arguments = (self.home, self.output, self.state, catalog)
        hosts: list[Host] = [
            host(*arguments, dry_run=self.dry_run, refresh=refresh) for host in (Antigravity, Claude, Codex)
        ]
        finished: dict[str, set[str]] = {"cursor": set()}
        for host in hosts:
            if host.name in self.skip_hosts:
                continue
            packages = [package for package in self.packages if package.host == host.name]
            try:
                host.converge(packages)
                finished[host.name] = {*catalog.ignored, *host.in_use}
            except HostUnavailableError:
                print(f"ai-content: {host.name}: the command is not installed", file=sys.stderr)
            except ContentError as error:
                self.fail(host.name, error)
        return finished

    def converge_folders(self) -> None:
        for folder in self.folders:
            try:
                checked_path(self.home, folder.path)
                parts = folder.path.split("/")
                # The staging folder must not be in a folder that the host scans.
                root, below = self.home.joinpath(*parts[:-2]), "/".join(parts[-2:])
                if publish(folder.tree, root, below, dry_run=self.dry_run):
                    self.say(f"write {self.home / folder.path}")
                self.state[folder.path] = folder.host
            except (ContentError, OSError) as error:  # noqa: PERF203 - one failure must not stop the others
                self.fail(folder.path, error)
        wanted = {folder.path for folder in self.folders}
        for path in sorted(filter(is_folder, self.state)):
            if path in wanted or self.state[path] in self.skip_hosts:
                continue
            try:
                target = checked_path(self.home, path)
                if target.exists():
                    self.delete(target)
                del self.state[path]
            except (ContentError, OSError) as error:
                self.fail(path, error)

    def delete_trees(self, finished: dict[str, set[str]]) -> None:
        """Delete the built trees that are not declared. Codex cannot list a marketplace without its folder."""
        declared = {(package.host, package.marketplace) for package in self.packages}
        for tree in sorted(self.output.glob("[!.]*/[!.]*")):
            host, name = tree.parts[-2:]
            if host in finished and name not in finished[host] and (host, name) not in declared:
                self.delete(tree)
        # TEMPORARY: a host that did not finish can still use the trees of the earlier plugin bridge.
        if not self.failed and {"claude", "codex"} <= set(finished):
            for path in OLD_PATHS:
                if checked_path(self.home, path).exists():
                    self.delete(self.home / path)


def install(
    build: Build,
    catalog: Catalog,
    *,
    home: Path,
    output: Path,
    dry_run: bool = False,
    refresh: bool = False,
    skip_hosts: Sequence[str] = (),
) -> bool:
    """Converge each host and return True when there was no failure. The next run repairs a failure."""
    work = _Installer(build, home, output, skip_hosts, dry_run)
    try:
        work.write_trees()
        finished = work.converge_hosts(catalog, refresh)
        work.converge_folders()
        work.delete_trees(finished)
    finally:
        if not dry_run:
            save(home, work.state)
    return not work.failed
