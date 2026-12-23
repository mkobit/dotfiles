"""Check the plugin manifests of a tree that the ai-content compiler built."""

import json
from collections.abc import Iterator
from pathlib import Path

HOST_MANIFESTS = {
    "antigravity": Path("plugin.json"),
    "claude": Path(".claude-plugin/plugin.json"),
    "codex": Path(".codex-plugin/plugin.json"),
    "cursor": Path(".cursor-plugin/plugin.json"),
}


def _declared_skills(label: Path, package: Path, value: object, selected: set[Path]) -> Iterator[str]:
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
        elif not directory.is_dir():
            yield f"{label}: declared skills directory {entry!r} is missing or is not a directory"
        else:
            selected.update(skill.parent for skill in directory.glob("*/SKILL.md") if skill.is_file())


def _manifest_errors(label: Path, package: Path, host: str, selected: set[Path]) -> Iterator[str]:
    try:
        manifest = json.loads((package / HOST_MANIFESTS[host]).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        yield f"{label}: cannot read plugin manifest: {error}"
        return
    if not isinstance(manifest, dict):
        yield f"{label}: plugin manifest must be a JSON object"
        return
    if manifest.get("name") != package.name:
        yield f"{label}: name must match plugin identity {package.name!r}"
    for field in ("version", "description"):
        value = manifest.get(field)
        if not isinstance(value, str) or not value.strip():
            yield f"{label}: {field} must be a nonempty string"
    yield from _declared_skills(label, package, manifest.get("skills", []), selected)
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


def plugin_errors(root: Path, host: str) -> Iterator[str]:
    """Report broken manifests and skills that no manifest declares in the `plugins` folder of one host."""
    if not root.is_dir():
        yield f"{root}: plugins directory is missing"
        return
    for package in sorted(root.iterdir()):
        selected: set[Path] = set()
        yield from _manifest_errors((package / HOST_MANIFESTS[host]).relative_to(root), package, host, selected)
        for skill in sorted(package.rglob("SKILL.md")):
            if skill.is_file() and skill.parent not in selected:
                yield f"{skill.relative_to(root)}: skill is outside all declared skills directories"
