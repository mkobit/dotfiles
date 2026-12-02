"""Check manifests for rendered dotfiles plugin packages."""

import json
from collections.abc import Collection, Iterator, Mapping
from pathlib import Path
from typing import TypedDict

HOST_MANIFESTS = {
    "antigravity": Path("plugin.json"),
    "claude": Path(".claude-plugin/plugin.json"),
    "codex": Path(".codex-plugin/plugin.json"),
    "cursor": Path(".cursor-plugin/plugin.json"),
}


class AuthoredPlugin(TypedDict):
    """Fields used from the authored plugin template's catalog."""

    enabled: bool
    packages: dict[str, str]
    skills: dict[str, list[str]]


def _declared_skills(
    root: Path,
    manifest_path: Path,
    package: Path,
    value: object,
    excluded: set[Path],
    selected: set[Path],
) -> Iterator[str]:
    label = manifest_path.relative_to(root)
    paths = [value] if isinstance(value, str) else value
    if not isinstance(paths, list):
        yield f"{label}: skills must be a directory path or a list of directory paths"
        return
    for entry in paths:
        if not isinstance(entry, str) or not entry.strip():
            yield f"{label}: declared skills paths must be nonempty strings"
            continue
        path = Path(entry)
        directory = package / path
        if path.is_absolute() or ".." in path.parts or not directory.resolve().is_relative_to(package.resolve()):
            yield f"{label}: declared skills path {entry!r} must be relative and inside its package"
            continue
        deferred_skills = {skill for skill in excluded if skill.parent == directory}
        if not directory.is_dir() and (directory.exists() or not deferred_skills):
            yield f"{label}: declared skills directory {entry!r} is missing or is not a directory"
            continue
        selected.update(deferred_skills)
        selected.update(skill.parent for skill in directory.glob("*/SKILL.md") if skill.is_file())


def _manifest_errors(
    root: Path,
    path: Path,
    host: str,
    excluded: set[Path],
    selected: set[Path],
) -> Iterator[str]:
    label = path.relative_to(root)
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        yield f"{label}: cannot read plugin manifest: {error}"
        return
    if not isinstance(manifest, dict):
        yield f"{label}: plugin manifest must be a JSON object"
        return

    identity = label.parts[0]
    if manifest.get("name") != identity:
        yield f"{label}: name must match plugin identity {identity!r}"
    for field in ("version", "description"):
        value = manifest.get(field)
        if not isinstance(value, str) or not value.strip():
            yield f"{label}: {field} must be a nonempty string"

    package = path.parents[len(HOST_MANIFESTS[host].parts) - 1]
    yield from _declared_skills(root, path, package, manifest.get("skills", []), excluded, selected)
    if host == "codex":
        interface = manifest.get("interface", {})
        if not isinstance(interface, dict):
            yield f"{label}: interface must be a JSON object"
            return
        capabilities = interface.get("capabilities", [])
        names = sorted({skill.name for skill in selected})
        if not isinstance(capabilities, list) or any(not isinstance(name, str) for name in capabilities):
            yield f"{label}: interface.capabilities must be a list of skill names"
        elif sorted(capabilities) != names:
            yield f"{label}: interface.capabilities {capabilities!r} must match declared skills {names!r}"


def plugin_errors(
    root: Path,
    *,
    excluded_skills: Collection[Path] = (),
    catalog: Mapping[str, AuthoredPlugin] | None = None,
) -> Iterator[str]:
    """Report broken manifests and unexposed skills in a rendered marketplace.

    Excluded skills are marketplace-root-relative skill directories that were
    intentionally omitted from the render. Supply the authored catalog to also
    check host package and skill paths expected from the selected configuration.
    """
    if not root.is_dir():
        yield f"{root}: rendered plugins directory is missing"
        return

    excluded = {root / skill for skill in excluded_skills}
    covered: set[Path] = set()
    selected_by_manifest: dict[Path, set[Path]] = {}
    for host, location in HOST_MANIFESTS.items():
        # A host package lives at <plugin> or <plugin>/<variant>.
        paths = [*root.glob(f"*/{location}"), *root.glob(f"*/*/{location}")]
        for path in sorted(paths):
            if host == "antigravity" and path.parent.name.startswith("."):
                continue
            selected: set[Path] = set()
            yield from _manifest_errors(root, path, host, excluded, selected)
            selected_by_manifest[path] = selected
            covered.update(selected)

    for plugin in (catalog or {}).values():
        if not plugin["enabled"]:
            continue
        for host, package_path in plugin["packages"].items():
            if host not in HOST_MANIFESTS:
                continue
            package = root / Path(package_path).relative_to("plugins")
            manifest = package / HOST_MANIFESTS[host]
            if manifest not in selected_by_manifest:
                yield f"{manifest.relative_to(root)}: configured host manifest is missing"
                continue
            for name in plugin["skills"].get(host, []):
                skill = package / "skills" / name / "SKILL.md"
                if not skill.is_file():
                    yield f"{skill.relative_to(root)}: configured skill is missing"
                elif skill.parent not in selected_by_manifest[manifest]:
                    yield f"{manifest.relative_to(root)}: does not declare configured skill {name!r}"

    for skill in sorted(root.rglob("SKILL.md")):
        if skill.is_file() and skill.parent not in covered:
            yield f"{skill.relative_to(root)}: rendered skill is outside all declared skills directories"
