"""Read the locally authored portion of the AI catalog from the source tree."""

from pathlib import Path

AUTHORED = Path(__file__).resolve().parents[3] / "src/chezmoi/.ai-authored/dotfiles"


def authored_inventory(root: Path, catalog: dict, host: str) -> dict[str, set[Path]]:
    """Return the local plugin names and skill paths selected for a host."""
    default_hosts = catalog["default_hosts"]
    if host not in catalog["marketplaces"]["dotfiles"].get("hosts", default_hosts):
        return {}

    inventory: dict[str, set[Path]] = {}
    declarations = catalog.get("authored_plugins", {}).get("dotfiles", {})
    for folder in sorted(path for path in root.iterdir() if path.is_dir()):
        declaration = declarations.get(folder.name, {})
        if host not in declaration.get("hosts", default_hosts):
            continue

        skills = inventory.setdefault(folder.name, set())
        for path in folder.rglob("SKILL.md*"):
            parts = path.relative_to(folder).parts
            if parts[0] == host:
                parts = parts[1:]
            if len(parts) >= 3 and parts[0] == "skills" and ".evals" not in parts:
                skill = declaration.get("skills", {}).get(parts[1], {})
                if host in skill.get("hosts", declaration.get("hosts", default_hosts)):
                    skills.add(Path(*parts[1:-1]))
    return inventory
