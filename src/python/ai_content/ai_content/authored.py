"""Build one tree for each host from the authored source of a marketplace."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Iterable, Mapping, Sequence

from ai_content.catalog import HOSTS, Authored, AuthoredPlugin, Catalog, check_name
from ai_content.marketplace import HostPackage, Plugin, add_index, json_file, read_json
from ai_content.tree import (
    ContentError,
    Directory,
    Entry,
    File,
    Link,
    Tree,
    add_entry,
    add_tree,
    digest,
    read_tree,
    resolve,
    subtree,
)

if TYPE_CHECKING:
    from pathlib import Path

    from ai_content.pieces import PluginSkill

_MANIFESTS = {
    "antigravity": "plugin.json",
    "claude": ".claude-plugin/plugin.json",
    "codex": ".codex-plugin/plugin.json",
    "cursor": ".cursor-plugin/plugin.json",
}
# Top-level names of a package that have a meaning. A different case is the same name on macOS.
_RESERVED = ("skills", *HOSTS, *(path.split("/")[0] for path in _MANIFESTS.values()))


# Files and folders that help an author, at any depth
_AUTHORING = {".evals", ".gitignore", ".gitkeep", "AGENTS.md", "CLAUDE.md", "GEMINI.md", "RULE.md"}
_TEMPLATE = ".tmpl"


def _is_content(path: str) -> bool:
    """Return False for an authoring file, and for a file that Python or macOS adds."""
    parts = path.split("/")
    return (
        not _AUTHORING.intersection(parts)
        and "__pycache__" not in parts
        and parts[-1] != ".DS_Store"
        and not path.endswith((".pyc", ".mdc"))
    )


def _render(source: Mapping[str, Entry], rendered: Mapping[str, str], prefix: str) -> Tree:
    """Replace each template with its text from the catalog, without the suffix. Empty text omits the file."""
    result: Tree = {}
    for path, entry in source.items():
        if not (isinstance(entry, File) and path.endswith(_TEMPLATE)):
            result[path] = entry
            continue
        text = rendered.get(f"{prefix}/{path}")
        if text is None:
            raise ContentError(f"{path}: the catalog has no rendered text for this template")
        target = path[: -len(_TEMPLATE)]
        if target in source:
            raise ContentError(f"{path}: {target} is also a file")
        if text.strip():
            result[target] = File(text.encode(), entry.executable)
    return result


def _folders(root: Path) -> list[str]:
    """Return the folder names in ``root``. Another entry is an error."""
    if root.is_symlink() or not root.is_dir():
        raise ContentError(f"no folder {root}")
    entries = [entry for entry in sorted(root.iterdir()) if _is_content(entry.name)]
    other = [entry.name for entry in entries if entry.is_symlink() or not entry.is_dir()]
    if other:
        raise ContentError(f"{root} can contain only folders, found {', '.join(other)}")
    return [entry.name for entry in entries]


def _without(tree: Mapping[str, Entry], folders: Iterable[str]) -> Tree:
    removed = tuple(folders)
    return {
        path: entry
        for path, entry in tree.items()
        if not any(path == folder or path.startswith(f"{folder}/") for folder in removed)
    }


def _host_content(tree: Mapping[str, Entry], host: str) -> Tree:
    """Keep the content for one host. Move the content of <host>/ to the top of the package."""
    others = [other for other in HOSTS if other != host]
    content = _without(tree, [*others, *(_MANIFESTS[other].split("/")[0] for other in others)])
    own = f"{host}/skills"
    # The content below a link is not in the tree, so the package would omit it.
    linked = [path for path in ("skills", host, own) if isinstance(content.get(path), (File, Link))]
    if linked:
        raise ContentError(f"{linked[0]} must be a folder")
    result = _without(content, [host])
    for path, entry in sorted(subtree(content, host).items()):
        add_entry(result, path, entry)
    return result


def _is_folder(tree: Mapping[str, Entry], path: str) -> bool:
    real = resolve(tree, path)
    return real == "." or isinstance(tree.get(real), Directory)


def _manifest(
    market: Authored, name: str, plugin: AuthoredPlugin, host: str, skills: Sequence[str]
) -> Mapping[str, Any]:
    """Return the manifest without its version."""
    author = market.owner if plugin.author is None else plugin.author
    manifest: dict[str, Any] = {"name": name, "description": plugin.description, "author": {"name": author}}
    if skills:
        manifest["skills"] = ["./skills"] if host == "antigravity" else "./skills"
    if host == "codex":
        text = plugin.codex
        manifest["interface"] = {
            "displayName": name if text.display_name is None else text.display_name,
            "shortDescription": plugin.description,
            **({} if text.long_description is None else {"longDescription": text.long_description}),
            "developerName": author,
            "category": "Productivity",
            **({"capabilities": list(skills)} if skills else {}),
            **({} if text.default_prompt is None else {"defaultPrompt": list(text.default_prompt)}),
        }
    return manifest


def _check_native(package: Mapping[str, Entry], manifest: Mapping[str, Any], name: str, file: str) -> None:
    if manifest.get("name") != name:
        raise ContentError(f"{file}: name must be {name!r}")
    skills = manifest.get("skills", [])
    paths = [skills] if isinstance(skills, str) else skills
    if not isinstance(paths, list) or not all(
        isinstance(path, str) and not path.startswith("/") and _is_folder(package, path) for path in paths
    ):
        raise ContentError(f"{file}: skills must name folders in the package")


def _package(
    market: Authored,
    name: str,
    plugin: AuthoredPlugin,
    host: str,
    source: Mapping[str, Entry],
    skills: Iterable[PluginSkill],
) -> Tree:
    package = _host_content(source, host)
    for skill in skills:
        if f"skills/{skill.name}" in package:
            raise ContentError(f"more than one source has the skill {skill.name!r}")
        add_tree(package, f"skills/{skill.name}", skill.tree)
    package = _without(package, [f"skills/{skill}" for skill, hosts in plugin.skills.items() if host not in hosts])
    path = _MANIFESTS[host]
    native = read_json(package, path)
    if native is None:
        names = sorted(item for item in subtree(package, "skills") if "/" not in item)
        found = [check_name(item, "skill folder") for item in names if _is_folder(package, f"skills/{item}")]
        manifest = _manifest(market, name, plugin, host, found)
        unversioned = dict(package)
        add_entry(unversioned, path, json_file(manifest))
        add_entry(package, path, json_file({**manifest, "version": f"1.0.0+{digest(unversioned)[:12]}"}))
    else:
        _check_native(package, native, name, path)
    for link, entry in sorted(package.items()):
        # resolve rejects a link that leaves the package.
        if isinstance(entry, Link) and resolve(package, link) not in (".", *package):
            raise ContentError(f"link {link!r} has no target in the {host} package")
    return package


def _check_source(tree: Mapping[str, Entry], plugin: AuthoredPlugin, upstream: set[str]) -> None:
    """Reject a layout or a declaration that would lose content without a message."""
    for path in tree:
        if path.casefold() in _RESERVED and path not in _RESERVED:
            raise ContentError(f"{path!r} must be {path.casefold()!r}")
    roots = ("skills", *(f"{host}/skills" for host in HOSTS))
    unknown = [
        skill
        for skill in plugin.skills
        if skill not in upstream and all(f"{root}/{skill}" not in tree for root in roots)
    ]
    if unknown:
        raise ContentError(f"no skill folder for the declared skills {', '.join(sorted(unknown))}")


def _build_marketplace(
    market: Authored,
    folder: Path,
    default_hosts: tuple[str, ...],
    skills: Sequence[PluginSkill],
    upstream: Mapping[str, set[str]],
    rendered: Mapping[str, str],
) -> list[HostPackage]:
    folders = _folders(folder)
    if not folders:
        raise ContentError(f"{folder} has no plugin folder")
    # A plugin that gets all its skills from archives has no folder.
    missing = sorted(set(market.plugins) - set(folders) - set(upstream))
    if missing:
        raise ContentError(f"{folder} has no folder for the declared plugins {', '.join(missing)}")
    trees: dict[str, Tree] = {}
    plugins: dict[str, list[Plugin]] = {}
    for name in sorted({*folders, *market.plugins}):
        check_name(name, f"{folder}: plugin folder")
        plugin = market.plugins.get(name, AuthoredPlugin(hosts=default_hosts))
        try:
            source = read_tree(folder / name) if name in folders else {}
            # The plugin README is for readers of this repository.
            source = {path: entry for path, entry in source.items() if _is_content(path) and path != "README.md"}
            source = _render(source, rendered, f"{market.name}/{name}")
            _check_source(source, plugin, upstream.get(name, set()))
            for host in plugin.hosts:
                own = [skill for skill in skills if skill.plugin == name and host in skill.hosts]
                if host in market.hosts and (own or name in folders):
                    package = _package(market, name, plugin, host, source, own)
                    add_tree(trees.setdefault(host, {}), f"plugins/{name}", package)
                    plugins.setdefault(host, []).append(Plugin(name, f"plugins/{name}"))
        except ContentError as error:
            raise ContentError(f"ai.authored_plugins.{market.name}.{name}: {error}") from error
    for host, tree in trees.items():
        add_index(tree, host, market.name, market.owner, market.display_name, plugins[host])
    return [
        HostPackage(f"ai.marketplaces.{market.name}", host, market.name, tuple(plugins[host]), tree)
        for host, tree in sorted(trees.items())
    ]


def build_authored(catalog: Catalog, root: Path, skills: Sequence[PluginSkill]) -> list[HostPackage]:
    """Return the host packages. ``root`` holds ``<marketplace>/<plugin>/`` folders."""
    declared = [name for market in catalog.authored for name in market.plugins]
    for skill in skills:
        if declared.count(skill.plugin) != 1:
            raise ContentError(
                f"skill {skill.name!r}: declare {skill.plugin!r} in one table of ai.authored_plugins, "
                f"found {declared.count(skill.plugin)}"
            )
    unknown = set(_folders(root)) - {market.name for market in catalog.authored} - catalog.ignored
    if unknown:
        raise ContentError(f"{root / min(unknown)} has no authored marketplace")
    # Also the skills that this machine does not select
    upstream: dict[str, set[str]] = {}
    for source in catalog.sources:
        for name, selection in source.select.items():
            if selection.plugin is not None:
                upstream.setdefault(selection.plugin, set()).add(name)
    return [
        package
        for market in catalog.authored
        for package in _build_marketplace(
            market, root / market.name, catalog.default_hosts, skills, upstream, catalog.rendered
        )
    ]
