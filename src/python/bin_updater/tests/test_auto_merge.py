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


def test_ruff_and_ty_version_gates_block_major_one(pytestconfig: pytest.Config) -> None:
    policy_file = pytestconfig.rootpath / "src/chezmoi/.chezmoidata/bin-updates.toml"
    policy = load_auto_merge_policy_from_toml(policy_file)

    for pkg in ("ruff", "ty"):
        minor = evaluate_update(
            policy,
            UpdateCandidate(target="dependabot", ecosystem="uv", name=pkg, old_version="0.10.1", new_version="0.11.0"),
        )
        major = evaluate_update(
            policy,
            UpdateCandidate(target="dependabot", ecosystem="uv", name=pkg, old_version="0.11.0", new_version="1.0.0"),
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
            UpdateCandidate(target="dependabot", ecosystem="uv", name="ty", old_version="0.11.0", new_version="1.0.0"),
        ],
    )
    assert decision.eligible is False
    assert decision.reason_code == "version-gate"
    assert "ty" in decision.reason

    empty = evaluate_group(policy, [])
    assert empty.eligible is False
    assert empty.reason_code == "invalid-input"


def test_normalization_and_collision_rejection() -> None:
    policy = parse_auto_merge_policy(
        {
            "mode": "dry-run",
            "max_bump": "minor",
            "dependabot": {
                "uv": {
                    "enabled": True,
                    "packages": {
                        "pytest_asyncio": {"enabled": False},
                    },
                },
                "github-actions": {
                    "enabled": False,
                    "max_bump": "patch",
                    "packages": {
                        "Actions/Checkout": {"enabled": True, "max_bump": "patch"},
                    },
                },
            },
        }
    )

    # PEP 503 normalization prevents opting back in via hyphen/case mismatch.
    assert (
        evaluate_update(
            policy,
            UpdateCandidate(
                target="dependabot", ecosystem="uv", name="pytest-asyncio", old_version="0.25.0", new_version="0.25.1"
            ),
        ).eligible
        is False
    )
    # github-actions key normalizes to github_actions and matches case-insensitively.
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

    with pytest.raises(ValidationError):
        parse_auto_merge_policy(
            {
                "dependabot": {
                    "github-actions": {"enabled": False},
                    "github_actions": {"enabled": True},
                }
            }
        )
    with pytest.raises(ValidationError):
        parse_auto_merge_policy(
            {
                "dependabot": {
                    "uv": {
                        "packages": {
                            "PyYAML": {"enabled": False},
                            "pyyaml": {"enabled": True},
                        }
                    }
                }
            }
        )
    with pytest.raises(ValidationError):
        parse_auto_merge_policy({"dependabot": {"npm": {"enabled": False}}})


def test_mode_off_prereleases_local_empty_allow_and_invalid_versions_fail_closed() -> None:
    off_policy = parse_auto_merge_policy({"mode": "off", "max_bump": "major"})
    off_decision = evaluate_update(
        off_policy, UpdateCandidate(target="bin", name="fzf", old_version="1.0.0", new_version="1.0.1")
    )
    assert off_decision.eligible is False
    assert off_decision.reason_code == "mode-off"

    with pytest.raises(ValidationError):
        parse_auto_merge_policy({"allow": ""})
    with pytest.raises(ValidationError):
        parse_auto_merge_policy({"allow": ","})
    with pytest.raises(ValidationError):
        parse_auto_merge_policy({"targets": {"bin": {"enabled": True, "allow": "   "}}})

    on_policy = parse_auto_merge_policy(
        {"mode": "on", "max_bump": "minor", "targets": {"bin": {"enabled": True, "allow": "<1.0.0"}}}
    )
    for old, new in [
        ("0.10.0", "0.11.0a1"),
        ("0.10.0", "0.10.1.dev1"),
        ("0.10.0", "0.10.0-1"),
        ("0.10.0", "0.10.0+local1"),
        ("0.10.1", "0.10.0"),
        ("vv0.10.0", "vv0.10.1"),
        ("not-a-version", "0.10.1"),
    ]:
        assert (
            evaluate_update(
                on_policy, UpdateCandidate(target="bin", name="fzf", old_version=old, new_version=new)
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


def test_tool_overrides_do_not_cross_target_boundaries() -> None:
    policy = parse_auto_merge_policy({"mode": "dry-run", "tools": {"fzf": {"enabled": True, "max_bump": "minor"}}})
    assert (
        evaluate_update(
            policy, UpdateCandidate(target="bin", name="fzf", old_version="0.60.0", new_version="0.61.0")
        ).eligible
        is True
    )
    assert (
        evaluate_update(
            policy, UpdateCandidate(target="ai_plugin", name="fzf", old_version="0.60.0", new_version="0.61.0")
        ).eligible
        is False
    )
    assert (
        evaluate_update(
            policy, UpdateCandidate(target="mise", name="fzf", old_version="0.60.0", new_version="0.61.0")
        ).eligible
        is False
    )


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
        (["."], "bin", None, ".", False),
        (["../fzf.toml"], "bin", None, "../fzf.toml", False),
        (
            ["src/chezmoi/.chezmoidata/bin/fzf.toml", "README.md"],
            "bin",
            None,
            "src/chezmoi/.chezmoidata/bin/fzf.toml",
            False,
        ),
        (["uv.lock"], "dependabot", "uv", None, True),
        (["./uv.lock"], "dependabot", "uv", None, False),
        (["uv.lock/"], "dependabot", "uv", None, False),
        (["pyproject.toml", "uv.lock"], "dependabot", "uv", None, True),
        (["uv.lock", "src/python/termbud/pyproject.toml"], "dependabot", "uv", None, True),
        (["uv.lock", "src/python/bin_updater/pyproject.toml"], "dependabot", "uv", None, False),
        (["uv.lock", "src/python/chezmoi_cli/pyproject.toml"], "dependabot", "uv", None, False),
        (["uv.lock", ".github/workflows/ci.yml"], "dependabot", "uv", None, False),
        (["../uv.lock"], "dependabot", "uv", None, False),
        (["/uv.lock"], "dependabot", "uv", None, False),
        (
            [".github/workflows/openshell-image.yml"],
            "dependabot",
            "github-actions",
            None,
            True,
        ),
        (
            [".github/workflows/openshell-image.yml", ".github/workflows/actions.lock"],
            "dependabot",
            "github-actions",
            None,
            False,
        ),
        ([".github/workflows/auto-merge.yml"], "dependabot", "github-actions", None, False),
        ([".github/workflows/auto-merge.yaml"], "dependabot", "github-actions", None, False),
        ([".github/workflows/binary-tool-updates.yml"], "dependabot", "github-actions", None, False),
        ([".github/workflows/verify-lockfile.yml"], "dependabot", "github-actions", None, False),
        ([".github/workflows/ci-retry-unallocated.yml"], "dependabot", "github-actions", None, False),
        ([".github/workflows/ci.yml"], "dependabot", "github-actions", None, False),
        ([".github/workflows/nested/ci.yml"], "dependabot", "github-actions", None, False),
        ([".github/actions/setup-mise/action.yml"], "dependabot", "github-actions", None, False),
        ([".github/actions/setup-chezmoi/action.yml"], "dependabot", "github-actions", None, False),
        ([".github/actions/custom/action.yml"], "dependabot", "github-actions", None, True),
        ([".github/actions/custom/evil-action.yml"], "dependabot", "github-actions", None, False),
        (["src/openshell/images/shared/Dockerfile"], "dependabot", "docker", None, True),
        (["src/openshell/images/shared/Dockerfile.base"], "dependabot", "docker", None, True),
        (["src/openshell/images/shared/Dockerfile.\nfoo"], "dependabot", "docker", None, False),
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


def test_cli_checks_files_file_mode_off_and_invalid_inputs(tmp_path: Path, pytestconfig: pytest.Config) -> None:
    policy_file: Path = pytestconfig.rootpath / "src/chezmoi/.chezmoidata/bin-updates.toml"

    # --check-files-only with valid files NEVER returns eligible=True.
    ok_files = tmp_path / "ok-files.json"
    ok_files.write_text(json.dumps([{"filename": "uv.lock", "previous_filename": None}]), encoding="utf-8")
    ok_result = runner.invoke(
        app,
        [
            "--policy-file",
            str(policy_file),
            "--files-file",
            str(ok_files),
            "--ecosystem",
            "uv",
            "--check-files-only",
            "--json",
        ],
    )
    assert ok_result.exit_code == 0
    ok_decision = json.loads(ok_result.stdout)
    assert ok_decision["eligible"] is False
    assert ok_decision["reason_code"] == "files-only"

    # mode = "off" short-circuits --check-files-only.
    off_policy = tmp_path / "off.toml"
    off_policy.write_text('[bin_updates.auto_merge]\nmode = "off"\n', encoding="utf-8")
    off_result = runner.invoke(
        app,
        [
            "--policy-file",
            str(off_policy),
            "--files-file",
            str(ok_files),
            "--ecosystem",
            "uv",
            "--check-files-only",
            "--json",
        ],
    )
    assert off_result.exit_code == 0
    assert json.loads(off_result.stdout)["reason_code"] == "mode-off"

    # Empty candidate array reports empty/no update candidates instead of mixed targets.
    empty_result = runner.invoke(
        app,
        ["--policy-file", str(policy_file), "--files-file", str(ok_files), "--ecosystem", "uv", "--json"],
        input="[]",
    )
    assert empty_result.exit_code == 0
    empty_decision = json.loads(empty_result.stdout)
    assert empty_decision["reason_code"] == "invalid-input"
    assert "no update candidates" in empty_decision["reason"]

    # Invalid JSON on stdin returns structured JSON instead of crashing.
    bad_json_result = runner.invoke(app, ["--policy-file", str(policy_file), "--json"], input="{not json")
    assert bad_json_result.exit_code == 0
    assert json.loads(bad_json_result.stdout)["reason_code"] == "invalid-input"

    # Non-check-files-only CLI requires --files-json or --files-file.
    missing_files_result = runner.invoke(
        app,
        ["--policy-file", str(policy_file), "--json"],
        input=json.dumps(
            [
                {
                    "target": "dependabot",
                    "ecosystem": "uv",
                    "name": "ruff",
                    "old_version": "0.15.0",
                    "new_version": "0.15.1",
                }
            ]
        ),
    )
    assert missing_files_result.exit_code == 0
    assert json.loads(missing_files_result.stdout)["reason_code"] == "invalid-input"

    # Non-string, non-null previous_filename is rejected.
    bad_prev = json.dumps([{"filename": "uv.lock", "previous_filename": 123}])
    bad_prev_result = runner.invoke(
        app,
        [
            "--policy-file",
            str(policy_file),
            "--files-json",
            bad_prev,
            "--ecosystem",
            "uv",
            "--check-files-only",
            "--json",
        ],
    )
    assert bad_prev_result.exit_code == 0
    assert json.loads(bad_prev_result.stdout)["reason_code"] == "invalid-input"

    # Code-fence breakout characters and Actions runner commands are sanitized in format_line().
    fence_result = runner.invoke(
        app,
        [
            "--policy-file",
            str(policy_file),
            "--files-json",
            json.dumps(["evil\n```\n##[error]spoof ::set-output::x"]),
            "--ecosystem",
            "uv",
            "--check-files-only",
        ],
    )
    assert fence_result.exit_code == 0
    assert "```" not in fence_result.stdout
    assert "##[" not in fence_result.stdout
    assert "::" not in fence_result.stdout
    assert "\n" not in fence_result.stdout.strip()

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
