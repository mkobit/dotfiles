from pathlib import Path

import pytest

tomllib = pytest.importorskip("tomllib", reason="Manifest validation requires Python 3.11 or later")


def test_gemini_web_manifest_references_exist():
    repo_root = Path(__file__).resolve().parents[4]
    catalog = repo_root / "src/chezmoi/.chezmoidata/ai"
    with (catalog / "gemini_web.toml").open("rb") as file:
        manifest = tomllib.load(file)["ai"]["gemini_web"]

    for name, path in manifest["authored_skills"].items():
        skill_dir = repo_root / path
        assert repo_root in skill_dir.resolve().parents, f"{name} points outside the repository: {path}"
        assert any((skill_dir / entry).is_file() for entry in ("SKILL.md", "SKILL.md.tmpl")), (
            f"{name} is missing SKILL.md or SKILL.md.tmpl at {path}"
        )

    plugin_keys = set()
    for directory in ("plugins", "skills"):
        for path in (catalog / directory).glob("*.toml"):
            with path.open("rb") as file:
                plugin_keys.update(tomllib.load(file)["ai"]["plugins"])

    for section in ("upstream_skills", "reference_overlays"):
        for name, entry in manifest[section].items():
            assert entry["plugin"] in plugin_keys, f"{section}.{name} refers to unknown plugin {entry['plugin']}"
