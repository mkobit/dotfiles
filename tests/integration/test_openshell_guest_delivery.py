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
