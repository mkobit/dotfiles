#!/usr/bin/env python3
"""Prepare, publish, or finish one declared OpenShell delivery task."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlencode

ROOT = Path("/tmp/openshell-delivery")  # noqa: S108 - One private workspace per disposable guest.
CODE = ROOT / "code"
TRACKER = ROOT / "beads"
SHA = re.compile(r"[a-f0-9]{40}")
REPO = re.compile(r"[a-zA-Z0-9-]+/[a-zA-Z0-9_.-]+")


@dataclass(frozen=True)
class Task:
    """Task fields supplied by the dispatcher."""

    repo: str
    base: str
    issue: str
    actor: str
    checks: tuple[str, ...]
    merge_pr: int | None = None

    @classmethod
    def read(cls, path: Path) -> Task:
        """Load and validate a task declaration."""
        data = json.loads(path.read_text())
        checks = data["checks"]
        if (
            not isinstance(checks, list)
            or not checks
            or any(not isinstance(check, str) or not check for check in checks)
        ):
            raise ValueError("List at least one required GitHub Actions check.")
        task = cls(**{**data, "checks": tuple(checks)})
        if not REPO.fullmatch(task.repo) or task.repo.split("/")[1] in {".", ".."}:
            raise ValueError("Enter a GitHub OWNER/REPO.")
        if not SHA.fullmatch(task.base):
            raise ValueError("Enter the full reviewed base SHA.")
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9-]+", task.issue) or not re.fullmatch(
            r"[a-zA-Z0-9][a-zA-Z0-9-]+", task.actor
        ):
            raise ValueError("Use a Beads issue ID and a distinct task actor.")
        if task.merge_pr is not None and (type(task.merge_pr) is not int or task.merge_pr <= 0):
            raise ValueError("Enter a positive PR number for merge permission.")
        return task

    @property
    def url(self) -> str:
        """Return the shared Git and Dolt remote."""
        return f"https://github.com/{self.repo}.git"

    @property
    def branch(self) -> str:
        """Return the feature branch assigned to this issue."""
        return f"openshell/{self.issue}"


def command(*args: str, cwd: Path, capture: bool = False) -> str:
    result = subprocess.run(args, cwd=cwd, check=True, capture_output=capture, text=True, timeout=180)
    return result.stdout if capture else ""


def github(task: Task, route: str, *, method: str = "GET", data: dict | None = None) -> list | dict:
    path = route if route == "/graphql" else f"/repos/{task.repo}{route}"
    args = [
        "/usr/bin/curl",
        "--silent",
        "--show-error",
        "--max-time",
        "20",
        "--request",
        method,
        "--header",
        f"Authorization: Bearer {os.environ['GITHUB_TOKEN']}",
        "--header",
        "Accept: application/vnd.github+json",
        "--header",
        "Content-Type: application/json",
        "--write-out",
        "\n%{http_code}",
        f"https://api.github.com{path}",
    ]
    if data is not None:
        args += ["--data-binary", "@-"]
    result = subprocess.run(
        args,
        input=json.dumps(data) if data is not None else None,
        capture_output=True,
        text=True,
        check=True,
        timeout=25,
    )
    body, status = result.stdout.rsplit("\n", 1)
    response = json.loads(body)
    if not status.startswith("2") or (isinstance(response, dict) and response.get("errors")):
        raise ValueError(f"GitHub rejected {method} {path} (HTTP {status}).")
    return response


def checkout(task: Task) -> None:
    CODE.mkdir(mode=0o700)
    command("git", "init", "--quiet", "--template=", cwd=CODE)
    command("git", "remote", "add", "origin", task.url, cwd=CODE)
    command(
        "git",
        "-c",
        "fetch.fsckObjects=true",
        "fetch",
        "--quiet",
        "--no-tags",
        "--depth=1",
        "origin",
        task.base,
        cwd=CODE,
    )
    if command("git", "rev-parse", "FETCH_HEAD", cwd=CODE, capture=True).strip() != task.base:
        raise ValueError("The Git checkout did not match the reviewed base.")
    command("git", "checkout", "--quiet", "-b", task.branch, task.base, cwd=CODE)
    print(CODE)


def tracker(task: Task, bd: str) -> None:
    if not (TRACKER / ".beads").exists():
        TRACKER.mkdir(mode=0o700, exist_ok=True)
        command("git", "init", "--quiet", cwd=TRACKER)
        command(
            bd,
            "--sandbox",
            "init",
            "--non-interactive",
            "--skip-hooks",
            "--skip-agents",
            "--prefix",
            task.issue.rsplit("-", 1)[0],
            "--remote",
            task.url,
            cwd=TRACKER,
        )
    else:
        command(bd, "--sandbox", "dolt", "pull", cwd=TRACKER)


def sync_beads(task: Task, bd: str) -> None:
    command(bd, "--actor", task.actor, "dolt", "push", "--no-adopt", cwd=TRACKER)


def claimed_issue(task: Task, bd: str) -> dict:
    issue = json.loads(command(bd, "--readonly", "show", task.issue, "--json", cwd=TRACKER, capture=True))[0]
    if issue["status"] != "in_progress" or issue["assignee"] != task.actor:
        raise ValueError("The task actor must own the Beads claim.")
    return issue


def verify_pr(task: Task, pr: dict, head: str) -> None:
    if (
        pr["head"]["sha"] != head
        or pr["head"]["ref"] != task.branch
        or pr["head"]["repo"]["full_name"].casefold() != task.repo.casefold()
        or pr["base"]["ref"] != "main"
        or pr["base"]["repo"]["full_name"].casefold() != task.repo.casefold()
    ):
        raise ValueError("The PR does not match the declared repository, branch, and signed head.")


def publish(task: Task, bd: str, title: str, body: str) -> None:
    head, parent = command("git", "rev-list", "--parents", "-n", "1", "HEAD", cwd=CODE, capture=True).split()
    origin = command("git", "remote", "get-url", "origin", cwd=CODE, capture=True).strip()
    commit_headers = command("git", "cat-file", "commit", head, cwd=CODE, capture=True).split("\n\n", 1)[0]
    if (
        parent != task.base
        or origin != task.url
        or not re.search(r"^gpgsig -----BEGIN SSH SIGNATURE-----$", commit_headers, re.MULTILINE)
    ):
        raise ValueError("Use a signed commit on the reviewed base and the declared remote.")
    if command("git", "status", "--porcelain", cwd=CODE, capture=True):
        raise ValueError("Clean the guest checkout before publishing.")
    tracker(task, bd)
    issue = claimed_issue(task, bd)
    command("git", "push", "origin", f"{head}:refs/heads/{task.branch}", cwd=CODE)
    if not github(task, f"/commits/{head}")["commit"]["verification"]["verified"]:
        raise ValueError("GitHub did not verify the pushed commit signature.")
    query = urlencode({"head": f"{task.repo.split('/')[0]}:{task.branch}", "base": "main", "state": "open"})
    existing = github(task, f"/pulls?{query}")
    pr = (
        existing[0]
        if existing
        else github(
            task,
            "/pulls",
            method="POST",
            data={
                "title": title,
                "head": task.branch,
                "base": "main",
                "body": body,
                "draft": True,
            },
        )
    )
    verify_pr(task, pr, head)
    if pr["html_url"] not in (issue.get("notes") or "").split():
        command(
            bd, "--sandbox", "--actor", task.actor, "update", task.issue, "--append-notes", pr["html_url"], cwd=TRACKER
        )
    sync_beads(task, bd)
    print(pr["html_url"])


def merge(task: Task, bd: str, head: str) -> None:
    route = f"/pulls/{task.merge_pr}"
    pr = github(task, route)
    verify_pr(task, pr, head)
    tracker(task, bd)
    issue = json.loads(command(bd, "--readonly", "show", task.issue, "--json", cwd=TRACKER, capture=True))[0]
    if pr["html_url"] not in (issue.get("notes") or "").split():
        raise ValueError("The Beads issue does not record this PR.")
    if pr["merged"] and issue["status"] == "closed":
        sync_beads(task, bd)
        print(pr["merge_commit_sha"])
        return
    if issue["status"] != "in_progress" or issue["assignee"] != task.actor:
        raise ValueError("The task actor must own the Beads claim.")
    if not pr["merged"]:
        verification = github(task, f"/commits/{head}")["commit"]["verification"]
        runs = github(task, f"/commits/{head}/check-runs?per_page=100")["check_runs"]
        passed = {
            run["name"] for run in runs if run["conclusion"] == "success" and run["app"]["slug"] == "github-actions"
        }
        if not verification["verified"] or not set(task.checks) <= passed:
            raise ValueError("Wait for the signed PR head to pass its declared checks.")
        if pr["draft"]:
            mutation = "mutation ReadyPilot($id: ID!) { markPullRequestReadyForReview(input: {pullRequestId: $id}) { pullRequest { isDraft headRefOid } } }"
            ready = github(
                task, "/graphql", method="POST", data={"query": mutation, "variables": {"id": pr["node_id"]}}
            )
            if ready["data"]["markPullRequestReadyForReview"]["pullRequest"] != {"isDraft": False, "headRefOid": head}:
                raise ValueError("GitHub did not mark the reviewed head ready.")
        result = github(task, f"{route}/merge", method="PUT", data={"sha": head, "merge_method": "squash"})
        pr = github(task, route)
        verify_pr(task, pr, head)
        if not result["merged"] or not pr["merged"] or pr["merge_commit_sha"] != result["sha"]:
            raise ValueError("GitHub did not confirm the merge.")
    command(
        bd,
        "--sandbox",
        "--actor",
        task.actor,
        "close",
        task.issue,
        "--reason",
        f"Merged {pr['html_url']} at {pr['merge_commit_sha']}.",
        cwd=TRACKER,
    )
    sync_beads(task, bd)
    print(pr["merge_commit_sha"])


def main() -> int:
    """Run the requested guest phase."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task", required=True, type=Path, help="Reviewed JSON task declaration")
    parser.add_argument("--bd", default="bd", help="Pinned Beads executable")
    sub = parser.add_subparsers(dest="phase", required=True)
    sub.add_parser("checkout")
    sub.add_parser("ready")
    sub.add_parser("claim")
    publication = sub.add_parser("publish")
    publication.add_argument("--title", required=True)
    publication.add_argument("--body-file", required=True, type=Path)
    merging = sub.add_parser("merge")
    merging.add_argument("--head", required=True)
    args = parser.parse_args()
    os.umask(0o077)
    os.environ.update(
        GIT_CONFIG_GLOBAL="/dev/null",
        GIT_CONFIG_NOSYSTEM="1",
        GIT_TERMINAL_PROMPT="0",
        GIT_ASKPASS="/usr/local/libexec/openshell/github-askpass",
        LC_ALL="C",
        DOLT_ROOT_PATH=str(ROOT / "dolt"),
        BD_NO_REMOTE_ADOPT="1",
    )
    try:
        if not os.environ.get("GITHUB_TOKEN"):
            raise ValueError("Attach the task's GitHub provider.")
        task = Task.read(args.task)
        if args.phase == "merge" and (task.merge_pr is None or not SHA.fullmatch(args.head)):
            raise ValueError("Merge requires an authorized PR number and the exact signed head SHA.")
        ROOT.mkdir(mode=0o700, exist_ok=True)
        if ROOT.is_symlink() or ROOT.stat().st_uid != os.getuid() or ROOT.stat().st_mode & 0o077:
            raise ValueError("The guest delivery workspace must be private to the task user.")
        if args.phase == "checkout":
            checkout(task)
        else:
            (ROOT / "dolt").mkdir(mode=0o700, parents=True, exist_ok=True)
            if args.phase == "ready":
                tracker(task, args.bd)
                command(args.bd, "--readonly", "ready", "--json", cwd=TRACKER)
            elif args.phase == "claim":
                tracker(task, args.bd)
                command(args.bd, "--sandbox", "--actor", task.actor, "update", task.issue, "--claim", cwd=TRACKER)
                sync_beads(task, args.bd)
            elif args.phase == "publish":
                publish(task, args.bd, args.title, args.body_file.read_text())
            else:
                merge(task, args.bd, args.head)
    except subprocess.SubprocessError:
        print("A Git, GitHub, or Beads command failed. Check its output before retrying.", file=sys.stderr)
        return 1
    except (OSError, ValueError, TypeError, KeyError, IndexError) as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
