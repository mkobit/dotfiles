#!/usr/bin/env python3
"""Transfer an approved Git snapshot to local OpenShell and collect the result."""

import argparse
import fcntl
import json
import os
import re
import shlex
import stat
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path
from urllib.parse import urlsplit

OBJECT_ID = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")
SESSION_NAME = re.compile(r"sk-[0-9a-f]{12}")
BASE_REF = "refs/heads/sidekick-base"
RESULT_REF = "refs/heads/sidekick-result"
# Each path belongs to the newly created guest's private temporary directory.
CHECKOUT = "/tmp/sidekick-work"  # noqa: S108
GUEST_BUNDLE = "/tmp/sidekick-source.bundle"  # noqa: S108
SESSION_LABEL = "sidekick.session"
POLICY = """version: 1
filesystem_policy:
  read_only:
    - /bin
    - /usr
    - /lib
    - /lib64
    - /proc
    - /dev/urandom
    - /etc
    - /var/log
    - /sandbox
  read_write:
    - /tmp
    - /dev/null
landlock:
  compatibility: hard_requirement
network_policies: {}
"""
GUEST_GIT = """export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1 GIT_TERMINAL_PROMPT=0
export GIT_NO_REPLACE_OBJECTS=1
"""
GUEST_SETUP = (
    GUEST_GIT
    + """
test "$(id -u)" -ne 0
test -z "${GH_TOKEN-}${GITHUB_TOKEN-}${SSH_AUTH_SOCK-}"
git init --quiet --template= --object-format="$1" /tmp/sidekick-work
cd /tmp/sidekick-work
git config user.name 'OpenShell Sidekick'
git config user.email sidekick@example.invalid
git config commit.gpgsign false
git config core.hooksPath /dev/null
git -c fetch.fsckObjects=true fetch --quiet --no-tags /tmp/sidekick-source.bundle refs/heads/sidekick-base
test "$(git rev-parse FETCH_HEAD)" = "$2"
git switch --quiet --create work FETCH_HEAD
rm /tmp/sidekick-source.bundle
"""
)
GUEST_COLLECT = (
    GUEST_GIT
    + """
cd /tmp/sidekick-work
changes=$(git status --porcelain --untracked-files=all)
if test -n "$changes"; then
    echo 'Commit the files you want to return and remove untracked files before collecting.' >&2
    exit 1
fi
if test "$(git rev-parse HEAD)" = "$1"; then
    echo 'There are no guest commits to collect.' >&2
    exit 1
fi
git bundle create - HEAD "^$1"
"""
)


def git_environment() -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env.update(
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_CONFIG_NOSYSTEM="1",
        GIT_NO_REPLACE_OBJECTS="1",
        GIT_NO_LAZY_FETCH="1",
        GIT_TERMINAL_PROMPT="0",
    )
    return env


def git(repo: Path, *args: str, **kwargs) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        ["git", "--no-pager", "--literal-pathspecs", "-c", "maintenance.auto=false", "-C", str(repo), *args],
        env=git_environment(),
        check=True,
        timeout=120,
        **kwargs,
    )


def git_output(repo: Path, *args: str) -> str:
    return git(repo, *args, stdout=subprocess.PIPE).stdout.decode().strip()


def gateway_environment() -> dict[str, str]:
    env = dict(os.environ)
    for key in ("OPENSHELL_GATEWAY_ENDPOINT", "OPENSHELL_GATEWAY_INSECURE", "OPENSHELL_WORKSPACE"):
        env.pop(key, None)
    return env


def openshell(*args: str, timeout: int = 120, **kwargs) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        ["openshell", *args],
        env=gateway_environment(),
        stdin=subprocess.DEVNULL,
        check=True,
        timeout=timeout,
        **kwargs,
    )


def sandbox(action: str, gateway: str, *args: str, **kwargs) -> subprocess.CompletedProcess[bytes]:
    return openshell("sandbox", action, "-g", gateway, "--workspace", "default", *args, **kwargs)


def require_local_gateway(gateway: str) -> None:
    entries = json.loads(openshell("gateway", "list", "-o", "json", stdout=subprocess.PIPE).stdout)
    for entry in entries:
        if (
            entry["name"] == gateway
            and entry["type"] == "local"
            and not entry["is_remote"]
            and urlsplit(entry["endpoint"]).hostname in {"127.0.0.1", "::1", "localhost"}
        ):
            return
    raise ValueError("Select a named local gateway with a loopback endpoint.")


def init_bare(path: Path, object_format: str) -> None:
    path.mkdir()
    git(path, "init", "--quiet", "--bare", "--template=", f"--object-format={object_format}")


def path_scope(value: str) -> str:
    parts = value.split("/")
    if any(part.casefold() in {"", ".", "..", ".git"} for part in parts):
        raise argparse.ArgumentTypeError("Select a literal path relative to the repo root.")
    return value


def tree_entries(
    repo: Path,
    commit: str,
    paths: list[str],
) -> list[tuple[bytes, bytes, bytes]]:
    tree = git(repo, "ls-tree", "-r", "--full-tree", "-z", commit, "--", *paths, stdout=subprocess.PIPE)
    entries = []
    for entry in tree.stdout.split(b"\0")[:-1]:
        metadata, path = entry.split(b"\t", 1)
        mode, kind, oid = metadata.split()
        if kind != b"blob" or mode not in {b"100644", b"100755"}:
            raise ValueError(f"Select only regular files. Unsupported Git entry {os.fsdecode(path)!r}.")
        entries.append((mode, oid, path))
    return entries


def create_snapshot(
    repo: Path,
    commit: str,
    paths: list[str],
    snapshot: Path,
    bundle: Path,
) -> tuple[str, str, dict[str, bool]]:
    if not OBJECT_ID.fullmatch(commit) or git_output(repo, "rev-parse", "--verify", f"{commit}^{{commit}}") != commit:
        raise ValueError("Use the full object ID of a reviewed commit.")
    entries = tree_entries(repo, commit, paths)
    selected = {os.fsdecode(path) for _, _, path in entries}
    scopes = {}
    for path in paths:
        if path in selected:
            scopes[path] = False
        elif any(name.startswith(path + "/") for name in selected):
            scopes[path] = True
        else:
            raise ValueError(f"The reviewed commit has no selected files under {path!r}.")

    object_format = git_output(repo, "rev-parse", "--show-object-format")
    init_bare(snapshot, object_format)
    objects = sorted({oid for _, oid, _ in entries})
    with tempfile.TemporaryFile() as pack:
        # Passing only blob IDs, without --revs, leaves all source commits out of the pack.
        git(repo, "pack-objects", "--stdout", input=b"\n".join(objects) + b"\n", stdout=pack)
        pack.seek(0)
        git(snapshot, "unpack-objects", "-q", stdin=pack)

    index = b"".join(mode + b" " + oid + b"\t" + path + b"\0" for mode, oid, path in entries)
    git(snapshot, "update-index", "-z", "--index-info", input=index)
    tree = git_output(snapshot, "write-tree")
    base = git_output(
        snapshot,
        "-c",
        "user.name=OpenShell Sidekick",
        "-c",
        "user.email=sidekick@example.invalid",
        "commit-tree",
        tree,
        "-m",
        "Approved OpenShell snapshot",
    )
    git(snapshot, "update-ref", BASE_REF, base)
    git(snapshot, "bundle", "create", str(bundle), BASE_REF)
    return base, object_format, scopes


def private_state(directory: Path) -> None:
    directory.mkdir(parents=True, mode=0o700, exist_ok=True)
    info = directory.lstat()
    if info.st_uid != os.getuid() or not stat.S_ISDIR(info.st_mode) or info.st_mode & 0o077:
        raise ValueError("The state directory must be private, owned by you, and a real directory.")


def write_json(path: Path, data: dict) -> None:
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as temporary:
        json.dump(data, temporary, indent=2)
        temp_path = Path(temporary.name)
    temp_path.replace(path)


def guest_info(gateway: str, name: str) -> dict:
    return json.loads(sandbox("get", gateway, name, "-o", "json", stdout=subprocess.PIPE).stdout)


def owned_guest(state: dict) -> dict:
    guest = guest_info(state["gateway"], state["name"])
    if (
        guest["name"] != state["name"]
        or guest["labels"].get(SESSION_LABEL) != state["token"]
        or state.get("guest_id", guest["id"]) != guest["id"]
    ):
        raise ValueError("Session metadata does not match the live sandbox.")
    return guest


def start(args: argparse.Namespace) -> None:
    require_local_gateway(args.gateway)
    subprocess.run(
        ["docker", "image", "inspect", "--format", "{{.Id}}", "--", args.image],
        stdout=subprocess.DEVNULL,
        check=True,
        timeout=20,
    )
    token = uuid.uuid4().hex
    name = "sk-" + token[:12]
    directory = args.state_dir / name
    directory.mkdir(mode=0o700)
    snapshot = directory / "snapshot.git"
    bundle = directory / "source.bundle"
    base, object_format, scopes = create_snapshot(args.repo, args.commit, args.paths, snapshot, bundle)
    policy = directory / "policy.yaml"
    policy.write_text(POLICY)
    state = {
        "name": name,
        "token": token,
        "gateway": args.gateway,
        "image": args.image,
        "source_commit": args.commit,
        "base": base,
        "object_format": object_format,
        "scopes": scopes,
    }
    state_file = directory / "session.json"
    write_json(state_file, state)
    try:
        sandbox(
            "create",
            args.gateway,
            "--name",
            name,
            "--from",
            args.image,
            "--policy",
            str(policy),
            "--label",
            f"{SESSION_LABEL}={token}",
            "--no-auto-providers",
            "--detach",
            "--tty",
            "--timeout",
            "180",
            "--",
            "timeout",
            "3600",
            "env",
            "HISTFILE=/tmp/sidekick-bash-history",
            "/bin/bash",
            "--noprofile",
            "--norc",
            "-i",
            timeout=190,
        )
        state["guest_id"] = owned_guest(state)["id"]
        write_json(state_file, state)
        sandbox("upload", args.gateway, "--no-git-ignore", name, str(bundle), GUEST_BUNDLE)
        sandbox(
            "exec",
            args.gateway,
            "--no-tty",
            "--no-login-shell",
            name,
            "--",
            "/bin/sh",
            "-ec",
            GUEST_SETUP,
            "setup",
            object_format,
            base,
        )
    except OSError, subprocess.SubprocessError, ValueError, KeyError:
        try:
            owned_guest(state)
            sandbox("delete", args.gateway, name)
        except OSError, subprocess.SubprocessError, ValueError, KeyError:
            print(f"Check whether sandbox {name} still exists. State is in {directory}.", file=sys.stderr)
        raise

    connect = ["openshell", "sandbox", "connect", "-g", args.gateway, "--workspace", "default", name]
    print(f"Session {name}")
    print(f"Source commit {args.commit}")
    print(f"Connect with {shlex.join(connect)}")
    print(f"Work in {CHECKOUT}. Detach from the shell with Ctrl-P then Ctrl-Q before collecting.")
    print(f"State is in {directory}")


def allowed(path: str, scopes: dict[str, bool]) -> bool:
    return any(path == name or (directory and path.startswith(name + "/")) for name, directory in scopes.items())


def verify_result(directory: Path, bundle: Path, state: dict, patch: Path, verified: Path) -> str:
    review = bundle.parent / "review.git"
    base = state["base"]
    init_bare(review, state["object_format"])
    git(
        review,
        "-c",
        "fetch.fsckObjects=true",
        "fetch",
        "--quiet",
        "--no-tags",
        str(directory / "source.bundle"),
        f"{BASE_REF}:{BASE_REF}",
    )
    heads = git_output(review, "bundle", "list-heads", str(bundle)).splitlines()
    if len(heads) != 1 or len(heads[0].split()) != 2:
        raise ValueError("Expected one result in the guest bundle.")
    result, ref = heads[0].split()
    if not OBJECT_ID.fullmatch(result) or ref != "HEAD" or result == base:
        raise ValueError("The guest bundle must contain one changed HEAD.")
    git(review, "bundle", "verify", str(bundle), stdout=subprocess.DEVNULL)
    git(review, "-c", "fetch.fsckObjects=true", "fetch", "--quiet", "--no-tags", str(bundle), f"HEAD:{RESULT_REF}")
    git(review, "fsck", "--strict", "--no-reflogs", stdout=subprocess.DEVNULL)
    if (
        git_output(review, "rev-parse", RESULT_REF) != result
        or git_output(review, "rev-list", "--max-parents=0", result) != base
        or git_output(review, "rev-list", "--min-parents=2", f"{base}..{result}")
    ):
        raise ValueError("The guest commits must be a linear series from the recorded snapshot.")
    for commit in git_output(review, "rev-list", f"{base}..{result}").splitlines():
        changed = git(
            review,
            "diff-tree",
            "--no-commit-id",
            "--no-renames",
            "--name-only",
            "-r",
            "-z",
            commit,
            stdout=subprocess.PIPE,
        ).stdout
        paths = [os.fsdecode(path) for path in changed.split(b"\0")[:-1]]
        for path in paths:
            if not allowed(path, state["scopes"]):
                raise ValueError(f"Guest commit changed a path outside the selected scope: {path!r}.")
        if paths:
            tree_entries(review, commit, paths)
    with patch.open("wb") as output:
        git(review, "diff", "--no-ext-diff", "--no-textconv", "--binary", base, result, "--", stdout=output)
    git(review, "symbolic-ref", "HEAD", RESULT_REF)
    git(review, "bundle", "create", str(verified), "HEAD", f"^{base}")
    return result


def print_patch(path: Path) -> None:
    with path.open(encoding="utf-8", errors="backslashreplace") as patch:
        for line in patch:
            print(
                "".join(
                    char if char in "\n\t" or char.isprintable() else char.encode("unicode_escape").decode()
                    for char in line
                ),
                end="",
            )


def collect(args: argparse.Namespace) -> None:
    directory = args.state_dir / args.session
    if not directory.is_dir():
        raise ValueError("No state exists for this session.")
    with (directory / "collect.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError("This session is already being collected.") from exc
        state = json.loads((directory / "session.json").read_text())
        if state["name"] != args.session or not state.get("guest_id"):
            raise ValueError("Session metadata is incomplete. Inspect its sandbox before cleanup.")
        receipt = directory / "result.json"
        patch = directory / "result.patch"
        bundle = directory / "result.bundle"
        if not receipt.exists():
            require_local_gateway(state["gateway"])
            owned_guest(state)
            with tempfile.TemporaryDirectory(dir=directory) as temporary:
                incoming = Path(temporary) / "result.bundle"
                diff = Path(temporary) / "result.patch"
                with incoming.open("wb") as output:
                    sandbox(
                        "exec",
                        state["gateway"],
                        "--no-tty",
                        "--no-login-shell",
                        state["name"],
                        "--",
                        "/bin/sh",
                        "-ec",
                        GUEST_COLLECT,
                        "collect",
                        state["base"],
                        stdout=output,
                    )
                verified = Path(temporary) / "verified.bundle"
                result = verify_result(directory, incoming, state, diff, verified)
                verified.replace(bundle)
                diff.replace(patch)
                write_json(receipt, {"source_commit": state["source_commit"], "base": state["base"], "result": result})
        print(f"Verified bundle {bundle}")
        print(f"Review patch {patch}")
        print_patch(patch)
        removed = directory / "guest-deleted"
        if not removed.exists():
            require_local_gateway(state["gateway"])
            owned_guest(state)
            sandbox("delete", state["gateway"], state["name"])
            removed.touch()


def session_name(value: str) -> str:
    if not SESSION_NAME.fullmatch(value):
        raise argparse.ArgumentTypeError("Use the session name printed by start.")
    return value


def main() -> int:
    default_state = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "openshell-sidekick"
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    starter = commands.add_parser("start", help="Copy selected files from a reviewed commit to a fresh sandbox.")
    starter.add_argument("--repo", type=Path, required=True, help="Local source repository.")
    starter.add_argument("--commit", required=True, help="Full ID of the reviewed commit.")
    starter.add_argument("--image", required=True, help="Trusted local image containing Git and Bash.")
    starter.add_argument("--gateway", default="openshell-microvm")
    starter.add_argument("--state-dir", type=Path, default=default_state)
    starter.add_argument("paths", nargs="+", type=path_scope, help="Literal paths relative to the repository root.")
    collector = commands.add_parser("collect", help="Verify and display the result, then remove its sandbox.")
    collector.add_argument("--state-dir", type=Path, default=default_state)
    collector.add_argument("session", type=session_name)
    args = parser.parse_args()
    args.state_dir = args.state_dir.expanduser().absolute()
    try:
        private_state(args.state_dir)
        if args.action == "start":
            start(args)
        else:
            collect(args)
    except (OSError, subprocess.SubprocessError, ValueError, KeyError) as exc:
        print(f"OpenShell sidekick: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
