"""Fill the checksums for the catalog versions on Renovate branches. This step has no write token."""

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import httpx2

from bin_updater.catalog_guard import DATA, git, parse_catalog, read_blob
from bin_updater.renovate_publish import BRANCH, BRANCH_PREFIX, Update
from bin_updater.sync import sync

CATALOG_DIRS = (f"{DATA}/bin", f"{DATA}/ai/plugins")


def changed_catalogs(baseline: str) -> list[tuple[str, str, str]]:
    """Return the branch, head commit, and path of each catalog that a Renovate branch changes."""
    remote = "refs/remotes/origin/"
    refs = git("for-each-ref", "--format=%(objectname) %(refname)", f"{remote}{BRANCH_PREFIX}*")
    found = []
    for line in refs.splitlines():
        head, ref = line.split(" ", 1)
        branch = ref.removeprefix(remote)
        if not BRANCH.fullmatch(branch):
            raise ValueError(f"Unexpected branch name: {branch!r}")
        paths = git("diff", "--no-renames", "--name-only", "-z", f"{baseline}...{head}", "--", *CATALOG_DIRS)
        found.extend((branch, head, path) for path in paths.split("\0") if path)
    return found


def fill_catalog(baseline: str, head: str, path: str, client: httpx2.Client, token: str | None) -> str | None:
    """Return the complete catalog for the version at `head`, or None if `head` needs no change."""
    before = read_blob(baseline, path)
    candidate = read_blob(head, path)
    pin, baseline_pin = parse_catalog(path, candidate), parse_catalog(path, before)
    version = pin.entry["version"]
    if version == baseline_pin.entry["version"]:
        return None
    # Use only the version from the branch. All other bytes come from trusted main.
    file = Path(path)
    file.write_text(re.sub(r'(?m)^version = "[^"\r\n]*"', lambda _: f"version = {json.dumps(version)}", before))
    try:
        sync(path, baseline, client, github_api_token=token)
        content = file.read_text()
        # A moved tag must not change the commit on a branch that a person possibly reviewed.
        reviewed = pin.entry["ref"] if pin.plugin else None
        if reviewed not in {None, baseline_pin.entry.get("ref"), parse_catalog(path, content).entry.get("ref")}:
            raise ValueError(f"The release tag moved after {reviewed} was pinned")
    finally:
        file.write_text(before)
    return None if content == candidate else content


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    baseline = os.environ["BIN_UPDATER_TRUSTED_MAIN"]
    updates: list[Update] = []
    failed = False
    with httpx2.Client(timeout=60, trust_env=False) as client:
        for branch, head, path in changed_catalogs(baseline):
            try:
                content = fill_catalog(baseline, head, path, client, os.environ.get("GITHUB_TOKEN"))
            except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError, httpx2.HTTPError) as error:
                print(f"{branch}: {path}: {error}", file=sys.stderr)
                failed = True
                continue
            print(f"{branch}: {path}: {'verified, no change' if content is None else 'checksums ready'}")
            if content is not None:
                updates.append({"branch": branch, "path": path, "content": content})
    if updates:
        args.output.write_text(json.dumps(updates))
    if failed:
        parser.exit(1)


if __name__ == "__main__":
    main()
