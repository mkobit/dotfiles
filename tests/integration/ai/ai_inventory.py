"""Read the locally authored portion of the AI catalog from Chezmoi's inputs."""

from collections.abc import Iterable
from pathlib import Path

AUTHORED_ROOT = Path(".local/share/dotfiles-ai/authored/dotfiles")


def authored_inventory(paths: Iterable[Path], catalog: dict, host: str) -> dict[str, set[Path]]:
    """Return the local plugin names and skill paths selected for a host."""
    default_hosts = catalog["default_hosts"]
    if host not in catalog["marketplaces"]["dotfiles"].get("hosts", default_hosts):
        return {}

    inventory: dict[str, set[Path]] = {}
    declarations = catalog.get("authored_plugins", {}).get("dotfiles", {})
    for path in paths:
        if path == AUTHORED_ROOT or not path.is_relative_to(AUTHORED_ROOT):
            continue
        plugin, *parts = path.relative_to(AUTHORED_ROOT).parts
        declaration = declarations.get(plugin, {})
        if host not in declaration.get("hosts", default_hosts):
            continue

        skills = inventory.setdefault(plugin, set())
        if parts and parts[0] == host:
            parts = parts[1:]
        if len(parts) >= 3 and parts[0] == "skills" and parts[-1] == "SKILL.md":
            skill = declaration.get("skills", {}).get(parts[1], {})
            if host in skill.get("hosts", declaration.get("hosts", default_hosts)):
                skills.add(Path(*parts[1:-1]))
    return inventory
