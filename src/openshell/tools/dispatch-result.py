#!/usr/bin/env python3
"""Verify a guest Git bundle in a private bare repository."""

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import BinaryIO

RESULT_REF = "refs/heads/dispatch-result"
BASE_REF = "refs/heads/dispatch-base"
SHA = re.compile(r"[0-9a-f]{40}")
MAX_BUNDLE_BYTES = 64 * 1024 * 1024
GIT_ENV = {
    "PATH": "/usr/bin:/bin",
    "LC_ALL": "C",
    "GIT_ALLOW_PROTOCOL": "file",
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_NO_LAZY_FETCH": "1",
    "GIT_NO_REPLACE_OBJECTS": "1",
    "GIT_TERMINAL_PROMPT": "0",
    "GIT_OPTIONAL_LOCKS": "0",
}


def git(
    repo: Path,
    *args: str,
    input: bytes | None = None,
    stdin: BinaryIO | int | None = None,
    stdout: BinaryIO | int | None = None,
) -> subprocess.CompletedProcess[bytes]:
    """Run Git with no global configuration, hooks, or network transports."""
    return subprocess.run(
        [
            "/usr/bin/git",
            "--no-pager",
            "-C",
            str(repo),
            "-c",
            f"core.hooksPath={os.devnull}",
            "-c",
            "maintenance.auto=false",
            "-c",
            "core.fsmonitor=false",
            *args,
        ],
        env=GIT_ENV,
        check=True,
        timeout=120,
        input=input,
        stdin=stdin,
        stdout=stdout,
    )


def output(repo: Path, *args: str) -> bytes:
    """Capture the output of a Git command."""
    return git(repo, *args, stdout=subprocess.PIPE).stdout


def validate_paths(paths: object) -> set[bytes]:
    """Accept only exact, relative UTF-8 paths from the host."""
    if not isinstance(paths, list) or not paths:
        raise ValueError("Expected a nonempty JSON list of authorized paths")
    allowed = set()
    for path in paths:
        if (
            not isinstance(path, str)
            or "\\" in path
            or any(ord(character) < 32 or ord(character) == 127 for character in path)
            or any(part.casefold() in {"", ".", "..", ".git"} for part in path.split("/"))
        ):
            raise ValueError("Authorized paths must be literal file paths relative to the repository root")
        allowed.add(path.encode())
    return allowed


def verify_changes(repo: Path, base: str, result: str, allowed: set[bytes]) -> None:
    """Require scoped regular files and preserve executable permissions."""
    changes = output(repo, "diff-tree", "--raw", "-r", "-z", "--no-abbrev", "--no-renames", base, result)
    if not changes:
        raise ValueError("The guest commit has no changes")
    fields = iter(changes.removesuffix(b"\0").split(b"\0"))
    for metadata, path in zip(fields, fields, strict=True):
        if path not in allowed:
            raise ValueError(f"Changed path is outside the authorized scope: {path!r}")
        old_mode, new_mode, _old, _new, status = metadata.removeprefix(b":").split()
        if old_mode not in {b"000000", b"100644", b"100755"} or new_mode not in {b"000000", b"100644", b"100755"}:
            raise ValueError(f"Unsupported file type: {path!r}")
        if status == b"D" or new_mode == old_mode or (status == b"A" and new_mode == b"100644"):
            continue
        raise ValueError(f"Executable permissions changed: {path!r}")


def verify(base_repo: Path, base: str, bundle: Path, destination: Path, paths: set[bytes]) -> dict[str, str]:
    """Import a single guest commit and verify its exact parent and changed paths."""
    if SHA.fullmatch(base) is None or output(base_repo, "cat-file", "-t", base).strip() != b"commit":
        raise ValueError("Expected a full reviewed SHA-1 commit ID")
    if not bundle.is_file() or not 0 < bundle.stat().st_size <= MAX_BUNDLE_BYTES:
        raise ValueError("Expected a regular Git bundle no larger than 64 MiB")
    if destination.exists() or destination.is_symlink():
        raise ValueError("The review repository already exists")

    with tempfile.TemporaryDirectory(prefix=".dispatch-review-", dir=destination.parent) as temporary:
        repo = Path(temporary) / "review.git"
        repo.mkdir(mode=0o700)
        git(repo, "init", "--quiet", "--bare", "--template=", "--object-format=sha1")
        with tempfile.TemporaryFile(dir=temporary) as pack:
            git(base_repo, "pack-objects", "--stdout", "--revs", input=(base + "\n").encode(), stdout=pack)
            pack.seek(0)
            git(repo, "index-pack", "--stdin", stdin=pack, stdout=subprocess.DEVNULL)
        git(repo, "update-ref", BASE_REF, base)
        heads = output(repo, "bundle", "list-heads", str(bundle)).splitlines()
        if len(heads) != 1:
            raise ValueError("Expected exactly one ref in the guest bundle")
        result, ref = heads[0].decode().split()
        if ref != RESULT_REF or SHA.fullmatch(result) is None:
            raise ValueError(f"Expected the guest bundle to contain {RESULT_REF}")
        git(repo, "bundle", "verify", str(bundle), stdout=subprocess.DEVNULL)
        git(
            repo,
            "-c",
            "fetch.fsckObjects=true",
            "fetch",
            "--quiet",
            "--no-tags",
            "--no-write-fetch-head",
            str(bundle),
            f"{RESULT_REF}:{RESULT_REF}",
        )
        git(repo, "fsck", "--strict", "--no-reflogs", stdout=subprocess.DEVNULL)
        if output(repo, "cat-file", "-t", result).strip() != b"commit" or output(
            repo, "rev-list", "--parents", "-n", "1", RESULT_REF
        ).split() != [result.encode(), base.encode()]:
            raise ValueError("The guest result must be one commit with the reviewed base as its only parent")
        verify_changes(repo, base, result, paths)
        tree = output(repo, "rev-parse", f"{result}^{{tree}}").decode().strip()
        repo.rename(destination)
    return {"base": base, "commit": result, "tree": tree}


def main() -> int:
    """Parse a host request and report the verified object IDs."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base_repo", type=Path)
    parser.add_argument("base_sha")
    parser.add_argument("bundle", type=Path)
    parser.add_argument("output_bare", type=Path)
    parser.add_argument("paths_json", help="JSON array with the authorized file paths")
    args = parser.parse_args()
    try:
        paths = validate_paths(json.loads(args.paths_json))
        print(
            json.dumps(verify(args.base_repo.resolve(), args.base_sha, args.bundle.absolute(), args.output_bare, paths))
        )
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"dispatch-result: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
