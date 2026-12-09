"""Verify repository and merge boundaries through the OpenShell delivery CLIs."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

OPENSHELL = Path(__file__).resolve().parents[2] / "src/openshell"
PROFILE = OPENSHELL / "tools/github-delivery-profile.py"


def render_profile(*args: str, repo: str = "example/reviewed") -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(PROFILE), "--repo", repo, "--id", "repo-pilot", *args],
        check=False,
        capture_output=True,
        text=True,
        timeout=10,
    )


def rest_writes(profile: dict) -> set[tuple[str, str, str]]:
    return {
        (endpoint["host"], rule["allow"]["method"], rule["allow"]["path"])
        for endpoint in profile["endpoints"]
        if endpoint["protocol"] == "rest"
        for rule in endpoint["rules"]
        if rule["allow"]["method"] != "GET"
    }


@pytest.mark.parametrize("merge_pr", [None, 172])
def test_profile_limits_writes_to_the_repo_and_optional_pr(merge_pr: int | None) -> None:
    flags = () if merge_pr is None else ("--merge-pr", str(merge_pr), "--resource-version", "7")
    result = render_profile(*flags)
    assert result.returncode == 0, result.stderr
    profile = json.loads(result.stdout)

    expected_writes = {
        ("github.com", "POST", "/example/reviewed.git/git-upload-pack"),
        ("github.com", "POST", "/example/reviewed.git/git-receive-pack"),
        ("api.github.com", "POST", "/repos/example/reviewed/pulls"),
    }
    graphql = [endpoint for endpoint in profile["endpoints"] if endpoint["protocol"] == "graphql"]
    if merge_pr is None:
        assert not graphql
        assert "resource_version" not in profile
    else:
        expected_writes.add(("api.github.com", "PUT", "/repos/example/reviewed/pulls/172/merge"))
        assert len(graphql) == 1
        assert graphql[0]["host"] == "api.github.com"
        assert graphql[0]["path"] == "/graphql"
        assert graphql[0]["rules"] == [
            {
                "allow": {
                    "operation_type": "mutation",
                    "operation_name": "ReadyPilot",
                    "fields": ["markPullRequestReadyForReview"],
                },
            },
        ]
        assert profile["resource_version"] == 7
    assert all(endpoint["enforcement"] == "enforce" for endpoint in profile["endpoints"])
    assert rest_writes(profile) == expected_writes


@pytest.mark.parametrize("flags", [(), ("--merge-pr", "172", "--resource-version", "7")], ids=["draft", "merge"])
def test_github_app_refresh_preserves_repository_scope(flags: tuple[str, ...]) -> None:
    token_result = render_profile(*flags)
    app_result = render_profile(*flags, "--github-app")
    assert token_result.returncode == 0, token_result.stderr
    assert app_result.returncode == 0, app_result.stderr

    token_profile = json.loads(token_result.stdout)
    app_profile = json.loads(app_result.stdout)
    assert app_profile["endpoints"] == token_profile["endpoints"]

    credential = {
        "name": "api_token",
        "env_vars": ["GITHUB_TOKEN"],
        "required": True,
        "auth_style": "bearer",
        "header_name": "Authorization",
    }
    assert token_profile["credentials"] == [credential]
    [app_credential] = app_profile["credentials"]
    refresh = app_credential.pop("refresh")
    assert app_credential == credential
    material = refresh.pop("material")
    assert refresh == {
        "strategy": "github_app_installation",
        "token_url": "https://api.github.com/app/installations/{installation_id}/access_tokens",
        "refresh_before": "300s",
        "max_lifetime": "3600s",
    }
    assert len(material) == 5
    assert {entry["name"] for entry in material} == {
        "client_id",
        "installation_id",
        "private_key",
        "repository_ids",
        "permissions",
    }
    for entry in material:
        assert entry["required"] is True
        assert entry.get("secret", False) is (entry["name"] == "private_key")
        assert entry.keys() <= {"name", "required", "secret"}


@pytest.mark.parametrize(
    ("repo", "flags"),
    [
        ("example/*", ()),
        ("example/reviewed", ("--merge-pr", "0")),
    ],
)
def test_invalid_scope_cannot_produce_a_profile(repo: str, flags: tuple[str, ...]) -> None:
    result = render_profile(*flags, repo=repo)

    assert result.returncode != 0
    assert result.stdout == ""


@pytest.mark.parametrize(
    ("merge_pr", "head"),
    [(None, "a" * 40), (172, "invalid-head")],
)
def test_merge_rejects_missing_authority_or_invalid_head_before_workspace_access(
    tmp_path: Path, merge_pr: int | None, head: str
) -> None:
    task = {
        "repo": "example/reviewed",
        "base": "b" * 40,
        "issue": "issue-1",
        "actor": "pilot-actor",
        "checks": ["test"],
    }
    if merge_pr is not None:
        task["merge_pr"] = merge_pr
    task_path = tmp_path / "task.json"
    task_path.write_text(json.dumps(task))
    result = subprocess.run(
        [
            sys.executable,
            str(OPENSHELL / "guest/github-delivery/delivery.py"),
            "--task",
            str(task_path),
            "merge",
            "--head",
            head,
        ],
        check=False,
        capture_output=True,
        text=True,
        timeout=10,
        cwd=tmp_path,
        env={"GITHUB_TOKEN": "test-token", "PATH": ""},
    )

    assert result.returncode != 0
    assert "Merge requires an authorized PR number and the exact signed head SHA" in result.stderr
    assert list(tmp_path.iterdir()) == [task_path]
