#!/usr/bin/env python3
"""Render a repo-scoped OpenShell profile for GitHub delivery."""

import argparse
import json
import re

REPOSITORY = re.compile(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,37}[a-zA-Z0-9])?/[a-zA-Z0-9_.-]{1,100}")
PROFILE_ID = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


def rest_endpoint(host: str, routes: list[tuple[str, str]]) -> dict:
    return {
        "host": host,
        "port": 443,
        "protocol": "rest",
        "enforcement": "enforce",
        "rules": [{"allow": {"method": method, "path": path}} for method, path in routes],
    }


def provider_profile(
    repo: str, profile_id: str, merge_pr: int | None, resource_version: int | None, *, github_app: bool = False
) -> dict:
    git = f"/{repo}.git"
    api = f"/repos/{repo}"
    git_routes = [
        ("GET", f"{git}/info/refs"),
        ("POST", f"{git}/git-upload-pack"),
        ("POST", f"{git}/git-receive-pack"),
    ]
    api_routes = [
        ("GET", api),
        ("GET", f"{api}/pulls"),
        ("GET", f"{api}/pulls/**"),
        ("GET", f"{api}/commits/**"),
        ("POST", f"{api}/pulls"),
    ]
    if merge_pr is not None:
        api_routes.append(("PUT", f"{api}/pulls/{merge_pr}/merge"))
    endpoints = [rest_endpoint("github.com", git_routes), rest_endpoint("api.github.com", api_routes)]
    if merge_pr is not None:
        endpoints.append(
            {
                "host": "api.github.com",
                "port": 443,
                "protocol": "graphql",
                "path": "/graphql",
                "enforcement": "enforce",
                "rules": [
                    {
                        "allow": {
                            "operation_type": "mutation",
                            "operation_name": "ReadyPilot",
                            "fields": ["markPullRequestReadyForReview"],
                        }
                    }
                ],
            }
        )

    credential: dict[str, object] = {
        "name": "api_token",
        "env_vars": ["GITHUB_TOKEN"],
        "required": True,
        "auth_style": "bearer",
        "header_name": "Authorization",
    }
    if github_app:
        credential["refresh"] = {
            "strategy": "github_app_installation",
            "token_url": "https://api.github.com/app/installations/{installation_id}/access_tokens",
            "refresh_before": "300s",
            "max_lifetime": "3600s",
            "material": [
                {"name": "client_id", "required": True},
                {"name": "installation_id", "required": True},
                {"name": "private_key", "required": True, "secret": True},
                {"name": "repository_ids", "required": True},
                {"name": "permissions", "required": True},
            ],
        }

    profile = {
        "id": profile_id,
        "display_name": f"GitHub delivery for {repo}",
        "category": "source_control",
        "credentials": [credential],
        "endpoints": endpoints,
        "binaries": ["/usr/bin/git", "/usr/bin/curl"],
    }
    if resource_version is not None:
        profile["resource_version"] = resource_version
    return profile


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True, help="GitHub OWNER/REPO")
    parser.add_argument("--id", required=True, help="OpenShell profile ID")
    parser.add_argument("--github-app", action="store_true", help="Use Gateway-managed GitHub App installation tokens")
    parser.add_argument("--merge-pr", type=int, help="Allow readying a draft and merging this PR number")
    parser.add_argument("--resource-version", type=int, help="Current profile version for an update")
    args = parser.parse_args()
    if not REPOSITORY.fullmatch(args.repo) or args.repo.split("/")[1] in {".", ".."}:
        parser.error("--repo must be an exact GitHub OWNER/REPO")
    if not PROFILE_ID.fullmatch(args.id):
        parser.error("--id must be lowercase kebab-case")
    if args.merge_pr is not None and args.merge_pr <= 0:
        parser.error("--merge-pr must be positive")
    if args.resource_version is not None and args.resource_version <= 0:
        parser.error("--resource-version must be positive")
    profile = provider_profile(args.repo, args.id, args.merge_pr, args.resource_version, github_app=args.github_app)
    print(json.dumps(profile, indent=2))


if __name__ == "__main__":
    main()
