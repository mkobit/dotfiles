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


def test_accepts_shared_package_for_multiple_hosts(plugin_errors, tmp_path):
    write_package(
        tmp_path,
        {
            ROOT_MANIFEST: {**IDENTITY, "skills": ["./skills"]},
            "sample/.claude-plugin/plugin.json": {**IDENTITY, "skills": "./skills"},
            "sample/.cursor-plugin/plugin.json": {**IDENTITY, "skills": "./skills"},
            CODEX_MANIFEST: {**IDENTITY, "skills": "./skills", "interface": {"capabilities": ["example"]}},
            SKILL: "# Example\n",
        },
    )

    assert list(plugin_errors(tmp_path)) == []


def test_variant_keeps_shared_identity_and_package_relative_root(plugin_errors, tmp_path):
    write_package(
        tmp_path,
        {
            "sample/codex/.codex-plugin/plugin.json": {
                **IDENTITY,
                "skills": "./skills",
                "interface": {"capabilities": ["example"]},
            },
            "sample/codex/skills/example/SKILL.md": "# Example\n",
        },
    )

    assert list(plugin_errors(tmp_path)) == []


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

    errors = list(plugin_errors(tmp_path))

    assert any(str(ROOT_MANIFEST) in error and field in error.lower() for error in errors), errors


@pytest.mark.parametrize("skill_root", ["./missing", "/outside", "../escape"])
def test_rejects_missing_or_unsafe_skill_root(plugin_errors, tmp_path, skill_root):
    write_package(tmp_path, {ROOT_MANIFEST: {**IDENTITY, "skills": skill_root}})

    errors = list(plugin_errors(tmp_path))

    assert any(str(ROOT_MANIFEST) in error and skill_root.removeprefix("./") in error for error in errors), errors


def test_reports_skill_outside_declared_roots(plugin_errors, tmp_path):
    orphan = "sample/unlisted/orphan/SKILL.md"
    write_package(
        tmp_path,
        {ROOT_MANIFEST: {**IDENTITY, "skills": ["./skills"]}, SKILL: "# Example\n", orphan: "# Orphan\n"},
    )

    errors = list(plugin_errors(tmp_path))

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

    errors = list(plugin_errors(tmp_path))

    assert any(str(CODEX_MANIFEST) in error and "capabilities" in error for error in errors), errors


def test_excluded_catalog_skill_accounts_for_absent_root(plugin_errors, tmp_path):
    write_package(
        tmp_path,
        {CODEX_MANIFEST: {**IDENTITY, "skills": "./skills", "interface": {"capabilities": ["upstream"]}}},
    )

    assert list(plugin_errors(tmp_path, excluded_skills=[Path("sample/skills/upstream")])) == []

    unrelated = list(plugin_errors(tmp_path, excluded_skills=[Path("sample/other/upstream")]))
    assert any(str(CODEX_MANIFEST) in error and "skills" in error for error in unrelated), unrelated


def test_reconciles_rendered_and_excluded_host_skills(plugin_errors, tmp_path):
    write_package(
        tmp_path,
        {
            CODEX_MANIFEST: {
                **IDENTITY,
                "skills": ["./skills", "./codex/skills"],
                "interface": {"capabilities": ["example", "upstream"]},
            },
            SKILL: "# Example\n",
        },
    )

    excluded = [Path("sample/codex/skills/upstream")]
    assert list(plugin_errors(tmp_path, excluded_skills=excluded)) == []


def test_excluded_catalog_skill_does_not_account_for_unknown_capability(plugin_errors, tmp_path):
    write_package(
        tmp_path,
        {CODEX_MANIFEST: {**IDENTITY, "skills": "./skills", "interface": {"capabilities": ["upstream", "unknown"]}}},
    )

    errors = list(plugin_errors(tmp_path, excluded_skills=[Path("sample/skills/upstream")]))

    assert any(str(CODEX_MANIFEST) in error and "capabilities" in error for error in errors), errors


@pytest.mark.parametrize(
    "missing_path",
    ["sample/codex/.codex-plugin/plugin.json", "sample/codex/skills/expected/SKILL.md"],
    ids=["host-manifest", "authored-skill"],
)
def test_catalog_requires_rendered_host_assets(plugin_errors, tmp_path, missing_path):
    catalog = {
        "sample": {"enabled": True, "packages": {"codex": "plugins/sample/codex"}, "skills": {"codex": ["expected"]}}
    }
    files = {
        "sample/codex/.codex-plugin/plugin.json": {
            **IDENTITY,
            "skills": "./skills",
            "interface": {"capabilities": ["expected"]},
        },
        "sample/codex/skills/expected/SKILL.md": "# Expected\n",
    }
    del files[missing_path]
    (tmp_path / "sample/codex/skills").mkdir(parents=True)
    write_package(tmp_path, files)

    errors = list(plugin_errors(tmp_path, catalog=catalog))

    assert any(missing_path in error for error in errors), errors
