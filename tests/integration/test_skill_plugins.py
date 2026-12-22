"""Test the manifest checker against rendered skill packages."""

import json
import runpy
from pathlib import Path

import pytest

CHECKER = Path(__file__).resolve().parents[2] / "scripts/check_skill_plugins.py"
CODEX_MANIFEST = Path("sample/.codex-plugin/plugin.json")
ROOT_MANIFEST = Path("sample/plugin.json")
SKILL = Path("sample/skills/example/SKILL.md")
IDENTITY = {"name": "sample", "version": "1.0.0", "description": "A sample plugin."}


@pytest.fixture(scope="module")
def plugin_errors():
    return runpy.run_path(str(CHECKER))["plugin_errors"]


def write_package(root, files):
    for relative, content in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content if isinstance(content, str) else json.dumps(content), encoding="utf-8")


@pytest.mark.parametrize(
    ("host", "manifest"),
    [
        ("antigravity", {"plugin.json": {**IDENTITY, "skills": ["./skills"]}}),
        ("claude", {".claude-plugin/plugin.json": {**IDENTITY, "skills": "./skills"}}),
        ("cursor", {".cursor-plugin/plugin.json": {**IDENTITY, "skills": "./skills"}}),
        (
            "codex",
            {
                ".codex-plugin/plugin.json": {
                    **IDENTITY,
                    "skills": "./skills",
                    "interface": {"capabilities": ["example"]},
                }
            },
        ),
    ],
)
def test_accepts_package(plugin_errors, tmp_path, host, manifest):
    write_package(tmp_path, {SKILL: "# Example\n", **{f"sample/{path}": content for path, content in manifest.items()}})

    assert list(plugin_errors(tmp_path, host)) == []


@pytest.mark.parametrize(
    ("manifest", "field"),
    [
        pytest.param("{", "json", id="invalid-json"),
        pytest.param("[]", "object", id="nonobject"),
        pytest.param({**IDENTITY, "name": "different"}, "name", id="wrong-identity"),
        pytest.param({"name": "sample", "description": "A sample plugin."}, "version", id="missing-version"),
        pytest.param({**IDENTITY, "description": " "}, "description", id="blank-description"),
    ],
)
def test_reports_invalid_manifest(plugin_errors, tmp_path, manifest, field):
    write_package(tmp_path, {ROOT_MANIFEST: manifest})

    errors = list(plugin_errors(tmp_path, "antigravity"))

    assert any(str(ROOT_MANIFEST) in error and field in error.lower() for error in errors), errors


@pytest.mark.parametrize("skill_root", ["./missing", "/outside", "../escape"])
def test_rejects_missing_or_unsafe_skill_root(plugin_errors, tmp_path, skill_root):
    write_package(tmp_path, {ROOT_MANIFEST: {**IDENTITY, "skills": skill_root}})

    errors = list(plugin_errors(tmp_path, "antigravity"))

    assert any(str(ROOT_MANIFEST) in error and skill_root.removeprefix("./") in error for error in errors), errors


def test_reports_skill_outside_declared_roots(plugin_errors, tmp_path):
    orphan = "sample/unlisted/orphan/SKILL.md"
    write_package(
        tmp_path,
        {ROOT_MANIFEST: {**IDENTITY, "skills": ["./skills"]}, SKILL: "# Example\n", orphan: "# Orphan\n"},
    )

    errors = list(plugin_errors(tmp_path, "antigravity"))

    assert any(orphan in error for error in errors), errors


@pytest.mark.parametrize("capabilities", [[], ["example", "unknown"]], ids=["omitted", "extra"])
def test_reports_capability_mismatch(plugin_errors, tmp_path, capabilities):
    write_package(
        tmp_path,
        {
            CODEX_MANIFEST: {**IDENTITY, "skills": "./skills", "interface": {"capabilities": capabilities}},
            SKILL: "# Example\n",
        },
    )

    errors = list(plugin_errors(tmp_path, "codex"))

    assert any(str(CODEX_MANIFEST) in error and "capabilities" in error for error in errors), errors
