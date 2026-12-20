import json
from pathlib import Path

import pytest
from pydantic import ValidationError
from typer.testing import CliRunner

from bin_updater.auto_merge import (
    MAX_PR_FILES,
    TargetKind,
    UpdateCandidate,
    app,
    classify_bump,
    evaluate_group,
    evaluate_update,
    is_allowed_files,
    load_auto_merge_policy_from_toml,
    parse_auto_merge_policy,
)

runner = CliRunner()


def test_repo_policy_loads_in_dry_run_and_fails_closed(pytestconfig: pytest.Config) -> None:
    policy_file = pytestconfig.rootpath / "src/chezmoi/.chezmoidata/bin-updates.toml"
    policy = load_auto_merge_policy_from_toml(policy_file)

    assert policy.mode == "dry-run"

    unknown_bin = evaluate_update(
        policy, UpdateCandidate(target="bin", name="fzf", old_version="0.60.0", new_version="0.60.1")
    )
    assert unknown_bin.eligible is False
    assert unknown_bin.reason_code == "disabled"


def test_uv_version_gate_allows_minor_below_one_and_blocks_major(pytestconfig: pytest.Config) -> None:
    policy_file = pytestconfig.rootpath / "src/chezmoi/.chezmoidata/bin-updates.toml"
    policy = load_auto_merge_policy_from_toml(policy_file)

    minor = evaluate_update(
        policy,
        UpdateCandidate(target="dependabot", ecosystem="uv", name="uv", old_version="0.10.1", new_version="0.11.0"),
    )
    major = evaluate_update(
        policy,
        UpdateCandidate(target="dependabot", ecosystem="uv", name="uv", old_version="0.11.0", new_version="1.0.0"),
    )

    assert minor.eligible is True
    assert minor.reason_code is None
    assert major.eligible is False
    assert major.reason_code == "version-gate"
    assert "<1.0.0" in major.reason


def test_grouped_dependabot_pr_is_all_or_nothing(pytestconfig: pytest.Config) -> None:
    policy_file = pytestconfig.rootpath / "src/chezmoi/.chezmoidata/bin-updates.toml"
    policy = load_auto_merge_policy_from_toml(policy_file)

    decision = evaluate_group(
        policy,
        [
            UpdateCandidate(
                target="dependabot", ecosystem="uv", name="ruff", old_version="0.15.0", new_version="0.15.1"
            ),
            UpdateCandidate(target="dependabot", ecosystem="uv", name="uv", old_version="0.11.0", new_version="1.0.0"),
        ],
    )
    assert decision.eligible is False
    assert decision.reason_code == "version-gate"
    assert "uv" in decision.reason

    empty = evaluate_group(policy, [])
    assert empty.eligible is False
    assert empty.reason_code == "invalid-input"


def test_rule_precedence_uses_exact_matches_only() -> None:
    policy = parse_auto_merge_policy(
        {
            "mode": "dry-run",
            "max_bump": "minor",
            "targets": {
                "mise": {"enabled": True, "max_bump": "patch"},
            },
            "tools": {
                "mise-python": {"allow": "<3.15.0"},
                "fzf": {"enabled": True, "max_bump": "minor"},
            },
            "dependabot": {
                "github_actions": {
                    "enabled": False,
                    "max_bump": "patch",
                    "packages": {
                        "actions/checkout": {"enabled": True, "max_bump": "patch"},
                        "actions/*": {"enabled": True, "max_bump": "patch"},
                    },
                }
            },
        }
    )

    assert (
        evaluate_update(
            policy, UpdateCandidate(target="mise", name="mise-node", old_version="22.1.0", new_version="22.1.1")
        ).eligible
        is True
    )
    assert (
        evaluate_update(
            policy, UpdateCandidate(target="mise", name="mise-node", old_version="22.1.0", new_version="22.2.0")
        ).eligible
        is False
    )
    assert (
        evaluate_update(
            policy, UpdateCandidate(target="mise", name="mise-python", old_version="3.14.1", new_version="3.14.2")
        ).eligible
        is True
    )
    assert (
        evaluate_update(
            policy, UpdateCandidate(target="bin", name="fzf", old_version="0.60.0", new_version="0.61.0")
        ).eligible
        is True
    )
    assert (
        evaluate_update(
            policy,
            UpdateCandidate(
                target="dependabot",
                ecosystem="github-actions",
                name="actions/checkout",
                old_version="v6.0.0",
                new_version="v6.0.1",
            ),
        ).eligible
        is True
    )
    # Wildcard keys are NOT expanded; only exact matches apply.
    assert (
        evaluate_update(
            policy,
            UpdateCandidate(
                target="dependabot",
                ecosystem="github-actions",
                name="actions/cache",
                old_version="v4.0.0",
                new_version="v4.0.1",
            ),
        ).eligible
        is False
    )


def test_mode_off_prereleases_and_invalid_versions_fail_closed() -> None:
    off_policy = parse_auto_merge_policy({"mode": "off", "max_bump": "major"})
    off_decision = evaluate_update(
        off_policy, UpdateCandidate(target="bin", name="fzf", old_version="1.0.0", new_version="1.0.1")
    )
    assert off_decision.eligible is False
    assert off_decision.reason_code == "mode-off"

    on_policy = parse_auto_merge_policy(
        {"mode": "on", "max_bump": "minor", "targets": {"bin": {"enabled": True, "allow": "<1.0.0"}}}
    )
    assert (
        evaluate_update(
            on_policy, UpdateCandidate(target="bin", name="fzf", old_version="0.10.0", new_version="0.11.0a1")
        ).eligible
        is False
    )
    assert (
        evaluate_update(
            on_policy, UpdateCandidate(target="bin", name="fzf", old_version="0.10.0", new_version="0.10.1.dev1")
        ).eligible
        is False
    )
    assert (
        evaluate_update(
            on_policy, UpdateCandidate(target="bin", name="fzf", old_version="0.10.1", new_version="0.10.0")
        ).eligible
        is False
    )
    assert (
        evaluate_update(
            on_policy, UpdateCandidate(target="bin", name="fzf", old_version="not-a-version", new_version="0.10.1")
        ).eligible
        is False
    )


def test_classify_bump_supports_semver_calver_epoch_and_temurin() -> None:
    assert classify_bump("v1.2.3", "v1.2.4") == "patch"
    assert classify_bump("v1.2.3", "v1.3.0") == "minor"
    assert classify_bump("v1.2.3", "v2.0.0") == "major"
    assert classify_bump("0.2.0", "1!0.1.0") == "major"
    assert classify_bump("2026.11.1", "2026.11.2") == "patch"
    assert classify_bump("2026.11.1", "2026.12.1") == "minor"
    assert classify_bump("2026.12.1", "2027.1.1") == "major"
    assert classify_bump("temurin-21.0.5+11.0.LTS", "temurin-21.0.5+12.0.LTS") == "patch"
    assert classify_bump("temurin-21.0.5+11.0.LTS", "temurin-21.0.6+7.0.LTS") == "patch"


def test_unknown_policy_key_is_rejected() -> None:
    with pytest.raises(ValidationError):
        parse_auto_merge_policy({"mode": "dry-run", "enabled": False})
    with pytest.raises(ValidationError):
        parse_auto_merge_policy({"unknown_key": True})


@pytest.mark.parametrize(
    ("files", "target", "ecosystem", "expected_catalog", "allowed"),
    [
        ([], "bin", None, "src/chezmoi/.chezmoidata/bin/fzf.toml", False),
        (["src/chezmoi/.chezmoidata/bin/fzf.toml"], "bin", None, "src/chezmoi/.chezmoidata/bin/fzf.toml", True),
        (
            ["src/chezmoi/.chezmoidata/bin/fzf.toml", "README.md"],
            "bin",
            None,
            "src/chezmoi/.chezmoidata/bin/fzf.toml",
            False,
        ),
        (["uv.lock"], "dependabot", "uv", None, True),
        (["pyproject.toml", "uv.lock"], "dependabot", "uv", None, True),
        (["uv.lock", ".github/workflows/ci.yml"], "dependabot", "uv", None, False),
        (["../uv.lock"], "dependabot", "uv", None, False),
        (["/uv.lock"], "dependabot", "uv", None, False),
        ([".github/workflows/ci.yml", ".github/workflows/actions.lock"], "dependabot", "github-actions", None, True),
        ([".github/workflows/nested/ci.yml"], "dependabot", "github-actions", None, False),
        ([".github/actions/setup-mise/action.yml"], "dependabot", "github-actions", None, True),
        ([".github/actions/setup-mise/evil-action.yml"], "dependabot", "github-actions", None, False),
        (["src/openshell/images/shared/Dockerfile"], "dependabot", "docker", None, True),
        (["src/openshell/images/shared/Dockerfile.base"], "dependabot", "docker", None, True),
        (["src/openshell/images/shared/entrypoint.sh"], "dependabot", "docker", None, False),
        (["src/openshell/other/Dockerfile"], "dependabot", "docker", None, False),
        (["foo.txt"], "dependabot", "npm", None, False),
    ],
)
def test_file_allowlists(
    files: list[str], target: TargetKind, ecosystem: str | None, expected_catalog: str | None, allowed: bool
) -> None:
    ok, _ = is_allowed_files(files, target, ecosystem=ecosystem, expected_catalog=expected_catalog)
    assert ok is allowed


def test_file_allowlist_fails_closed_at_github_cap() -> None:
    files = ["uv.lock"] * MAX_PR_FILES
    ok, reason = is_allowed_files(files, "dependabot", ecosystem="uv")
    assert ok is False
    assert str(MAX_PR_FILES) in reason


def test_cli_checks_renames_consistency_and_files_only(pytestconfig: pytest.Config) -> None:
    policy_file: Path = pytestconfig.rootpath / "src/chezmoi/.chezmoidata/bin-updates.toml"

    # Rename from outside allowlist is blocked.
    renamed = json.dumps([{"filename": "uv.lock", "previous_filename": "evil.py"}])
    rename_result = runner.invoke(
        app,
        [
            "--policy-file",
            str(policy_file),
            "--files-json",
            renamed,
            "--ecosystem",
            "uv",
            "--check-files-only",
            "--json",
        ],
    )
    assert rename_result.exit_code == 0
    assert json.loads(rename_result.stdout)["reason_code"] == "files"

    # Candidate ecosystem mismatch against --ecosystem is blocked.
    mismatch_payload = json.dumps(
        [
            {
                "target": "dependabot",
                "ecosystem": "github-actions",
                "name": "actions/checkout",
                "old_version": "v4.0.0",
                "new_version": "v4.0.1",
            }
        ]
    )
    mismatch_result = runner.invoke(
        app,
        ["--policy-file", str(policy_file), "--files-json", json.dumps(["uv.lock"]), "--ecosystem", "uv", "--json"],
        input=mismatch_payload,
    )
    assert mismatch_result.exit_code == 0
    assert json.loads(mismatch_result.stdout)["reason_code"] == "invalid-input"

    # --expected-catalog works for bin target.
    bin_payload = json.dumps([{"target": "bin", "name": "fzf", "old_version": "0.60.0", "new_version": "0.60.1"}])
    bin_result = runner.invoke(
        app,
        [
            "--policy-file",
            str(policy_file),
            "--files-json",
            json.dumps(["src/chezmoi/.chezmoidata/bin/fzf.toml"]),
            "--expected-catalog",
            "src/chezmoi/.chezmoidata/bin/fzf.toml",
            "--json",
        ],
        input=bin_payload,
    )
    assert bin_result.exit_code == 0
    assert json.loads(bin_result.stdout)["reason_code"] == "disabled"
