#!/usr/bin/env python3
"""Sign Git commits from an OpenShell guest with a host key."""

import argparse
import hashlib
import os
import re
import signal
import subprocess
import sys
import time
import uuid
from collections.abc import Callable
from pathlib import Path, PurePosixPath

MAX_PAYLOAD = 65536
OBJECT_ID = rb"(?:[0-9a-f]{40}|[0-9a-f]{64})"
POLL_INTERVAL_SECONDS = 0.2

# Git passes the unsigned commit as a file and expects its signature in a sibling file.
GUEST_SIGNER = """#!/bin/sh
set -eu
dir=${0%/*}
if [ "${1:-}" = -Y ] && [ "${2:-}" != sign ]; then
    exec /usr/bin/ssh-keygen "$@"
fi
[ "$#" -eq 7 ] && [ "$1" = -Y ] && [ "$2" = sign ] &&
    [ "$3" = -n ] && [ "$4" = git ] && [ "$5" = -f ] &&
    [ "$6" = "$dir/key.pub" ] || exit 1
tmp=$(mktemp "$dir/request.XXXXXX")
trap 'rm -f "$tmp"' EXIT
head -c 65537 "$7" > "$tmp"
ready=0
for i in $(seq 1 30); do
    [ -d "$dir" ] || exit 1
    if [ ! -e "$dir/signature" ] && [ ! -e "$dir/received" ] && ln "$tmp" "$dir/request" 2>/dev/null; then
        ready=1
        break
    fi
    sleep 1
done
[ "$ready" -eq 1 ] || { echo "Host signing relay busy" >&2; exit 1; }
for i in $(seq 1 30); do
    [ -d "$dir" ] || exit 1
    if [ -s "$dir/signature" ]; then
        cp "$dir/signature" "$7.sig"
        : > "$dir/received"
        exit 0
    fi
    sleep 1
done
echo "Host signing request expired" >&2
exit 1
"""


def validate_commit(
    payload: bytes,
    identity: str,
    expected_parent: str | None = None,
    expected_tree: str | None = None,
    expected_message_sha256: str | None = None,
) -> None:
    """Accept a commit that matches the authorized identity, object IDs, and message."""
    header, separator, message = payload.partition(b"\n\n")
    lines = header.splitlines()
    if not separator or not lines or not re.fullmatch(rb"tree " + OBJECT_ID, lines[0]):
        raise ValueError("Signing request is not a Git commit")
    if expected_tree is not None and lines[0] != b"tree " + expected_tree.encode():
        raise ValueError("Commit tree does not match the authorized object ID")
    if expected_message_sha256 is not None and hashlib.sha256(message).hexdigest() != expected_message_sha256:
        raise ValueError("Commit message does not match the authorized message")
    first_identity = 1
    while first_identity < len(lines) and re.fullmatch(rb"parent " + OBJECT_ID, lines[first_identity]):
        first_identity += 1
    if expected_parent is not None and lines[1:first_identity] != [b"parent " + expected_parent.encode()]:
        raise ValueError("Commit must have the authorized parent as its sole parent")
    identities = lines[first_identity:]
    identity_line = re.escape(identity.encode()) + rb" [0-9]+ [+-][0-9]{4}"
    if len(identities) != 2 or any(
        not re.fullmatch(field + b" " + identity_line, line)
        for field, line in zip((b"author", b"committer"), identities, strict=True)
    ):
        raise ValueError("Commit headers do not match the authorized signing identity")


def _configure_guest_relay(
    guest: Callable[..., subprocess.CompletedProcess[bytes]],
    relay: str,
    repo: str,
    name: str,
    email: str,
    public_key: bytes,
    signer_filename: str,
) -> None:
    """Install the public key, signer wrapper, and Git config inside the guest."""
    # Transfer only public data and configure the requested guest clone.
    guest(
        "sh",
        "-eu",
        "-c",
        'cat > "$1/key.pub"; chmod 600 "$1/key.pub"',
        "sh",
        relay,
        input=public_key,
        check=True,
    )
    guest(
        "sh",
        "-eu",
        "-c",
        'cat > "$1/$2"; chmod 700 "$1/$2"',
        "sh",
        relay,
        signer_filename,
        input=GUEST_SIGNER.encode(),
        check=True,
    )
    guest(
        "sh",
        "-eu",
        "-c",
        """
        repo=$1
        dir=$2
        signer=$5
        test "$(git -C "$repo" rev-parse --show-toplevel)" = "$repo"
        git -C "$repo" config --local user.name "$3"
        git -C "$repo" config --local user.email "$4"
        git -C "$repo" config --local user.signingkey "$dir/key.pub"
        git -C "$repo" config --local gpg.format ssh
        git -C "$repo" config --local gpg.ssh.program "$dir/$signer"
        git -C "$repo" config --local commit.gpgsign true
        """,
        "sh",
        repo,
        relay,
        name,
        email,
        signer_filename,
        check=True,
    )


def _poll_request(
    guest: Callable[..., subprocess.CompletedProcess[bytes]],
    relay: str,
    deadline: float,
    stop_requested: Callable[[], bool],
) -> bytes | None:
    """Poll the guest relay directory until a commit signing request arrives or the wait ends."""
    while time.monotonic() < deadline and not stop_requested():
        result = guest(
            "sh",
            "-eu",
            "-c",
            'test -f "$1/request" || exit 3; head -c 65537 "$1/request"',
            "sh",
            relay,
            stdout=subprocess.PIPE,
        )
        if result.returncode == 0:
            return result.stdout
        if result.returncode != 3:
            result.check_returncode()
        remaining = deadline - time.monotonic()
        if remaining <= 0 or stop_requested():
            break
        time.sleep(min(POLL_INTERVAL_SECONDS, remaining))
    return None


def _handle_request(
    guest: Callable[..., subprocess.CompletedProcess[bytes]],
    relay: str,
    key: str,
    environment: dict[str, str],
    payload: bytes,
    args: argparse.Namespace,
) -> None:
    """Validate, sign, and return one commit signature to the guest."""
    if len(payload) > MAX_PAYLOAD:
        raise ValueError("Signing request exceeds the size limit")
    if args.session:
        validate_commit(payload, args.identity)
    else:
        validate_commit(payload, args.identity, args.expected_parent, args.expected_tree, args.expected_message_sha256)
    signature = subprocess.run(
        ["ssh-keygen", "-Y", "sign", "-n", "git", "-f", key],
        input=payload,
        stdout=subprocess.PIPE,
        env=environment,
        check=True,
        timeout=15,
    ).stdout
    guest(
        "sh",
        "-eu",
        "-c",
        'cat > "$1/reply"; mv "$1/reply" "$1/signature"',
        "sh",
        relay,
        input=signature,
        check=True,
    )
    # Keep the reply available until Git's wrapper copies it, then unlink request last.
    guest(
        "sh",
        "-eu",
        "-c",
        """
        for i in $(seq 1 8); do
            if [ -f "$1/received" ]; then
                rm -f -- "$1/signature" "$1/received" "$1/request"
                exit 0
            fi
            sleep 1
        done
        exit 1
        """,
        "sh",
        relay,
        check=True,
    )


def sign_commit(args: argparse.Namespace, name: str, email: str) -> None:
    """Relay one or more commit signatures to the selected guest."""
    relay = f"/tmp/openshell-signing-{uuid.uuid4().hex}"  # noqa: S108 - Atomic guest mkdir below.
    base = ["openshell", "sandbox", "exec", "-g", args.gateway, "--no-tty", "--no-login-shell", args.sandbox, "--"]

    gateway_environment = dict(os.environ)
    gateway_environment.pop("OPENSHELL_GATEWAY_ENDPOINT", None)
    gateway_environment.pop("OPENSHELL_GATEWAY_INSECURE", None)

    def guest(*command: str, check: bool = False, **kwargs) -> subprocess.CompletedProcess[bytes]:
        return subprocess.run([*base, *command], env=gateway_environment, check=check, timeout=10, **kwargs)

    environment = dict(os.environ)
    environment.pop("SSH_AUTH_SOCK", None)
    key = str(args.key)
    public = subprocess.run(
        ["ssh-keygen", "-y", "-f", key], env=environment, check=True, capture_output=True, timeout=15
    ).stdout

    stop_requested = False

    def _request_stop(signum: int, frame: object) -> None:
        nonlocal stop_requested
        stop_requested = True

    previous_sigterm = signal.getsignal(signal.SIGTERM)
    previous_sigint = signal.getsignal(signal.SIGINT)
    signal.signal(signal.SIGTERM, _request_stop)
    signal.signal(signal.SIGINT, _request_stop)

    signer_filename = "sign.sh" if args.session else "sign"
    guest("mkdir", "-m", "700", relay, check=True)
    try:
        _configure_guest_relay(guest, relay, args.repo, name, email, public, signer_filename)
        deadline = time.monotonic() + args.timeout
        if not args.session:
            print(f"Ready for one signed commit in {args.sandbox}:{args.repo}", flush=True)
            payload = _poll_request(guest, relay, deadline, lambda: stop_requested)
            if payload is None:
                if stop_requested:
                    raise ValueError("Signing interrupted before a request arrived")
                raise ValueError("No signing request before the deadline")
            _handle_request(guest, relay, key, environment, payload, args)
            print("Host signature returned", flush=True)
            return

        print(
            f"Ready for session commit signing in {args.sandbox}:{args.repo} (up to {args.max_commits} commits)",
            flush=True,
        )
        signed_count = 0
        while signed_count < args.max_commits and time.monotonic() < deadline and not stop_requested:
            payload = _poll_request(guest, relay, deadline, lambda: stop_requested)
            if payload is None:
                break
            _handle_request(guest, relay, key, environment, payload, args)
            signed_count += 1
            print(f"Host signature {signed_count}/{args.max_commits} returned", flush=True)

        if signed_count >= args.max_commits:
            print(f"Session complete: signed {signed_count} commit(s)", flush=True)
        elif stop_requested:
            print(f"Session stopped: signed {signed_count} commit(s)", flush=True)
        else:
            print(f"Session timed out: signed {signed_count} commit(s)", flush=True)
    finally:
        try:
            guest("sh", "-c", 'rm -rf -- "$1"', "sh", relay)
        finally:
            signal.signal(signal.SIGTERM, previous_sigterm)
            signal.signal(signal.SIGINT, previous_sigint)


def main() -> int:
    """Run the host signer from the command line."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gateway", required=True)
    parser.add_argument("--sandbox", required=True)
    parser.add_argument("--repo", required=True, help="Absolute guest repository root")
    parser.add_argument("--key", required=True, type=Path, help="Dedicated host SSH private key")
    parser.add_argument("--identity", required=True, help="Git identity in the form Name <email>")
    parser.add_argument("--expected-parent", help="Require the commit to have this object ID as its sole parent")
    parser.add_argument("--expected-tree", help="Require the commit to have this tree object ID")
    parser.add_argument("--expected-message-sha256", help="SHA-256 of the exact commit message bytes")
    parser.add_argument(
        "--session",
        action="store_true",
        help="Keep the signing relay active for multiple commits in one session",
    )
    parser.add_argument(
        "--max-commits",
        type=int,
        default=10,
        help="Maximum commits to sign in --session mode (default: 10)",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=None,
        help="Seconds to wait (default: 120, or 3600 with --session)",
    )
    args = parser.parse_args()
    if args.timeout is None:
        args.timeout = 3600 if args.session else 120
    if args.max_commits < 1:
        parser.error("--max-commits must be at least 1")
    if args.session and any((args.expected_parent, args.expected_tree, args.expected_message_sha256)):
        parser.error(
            "--session cannot be combined with --expected-parent, --expected-tree, or --expected-message-sha256"
        )
    identity = re.fullmatch(r"([^<>\r\n]+) <([^<>\s]+)>", args.identity)
    if identity is None or not PurePosixPath(args.repo).is_absolute() or args.timeout <= 0:
        parser.error("Provide a Git identity, an absolute guest path, and a positive timeout")
    for object_id in (args.expected_parent, args.expected_tree):
        if object_id is not None and not re.fullmatch(OBJECT_ID, object_id.encode()):
            parser.error("Expected object IDs must be full hexadecimal hashes")
    if args.expected_message_sha256 is not None and not re.fullmatch(r"[0-9a-f]{64}", args.expected_message_sha256):
        parser.error("Expected message SHA-256 must be a lowercase hexadecimal digest")
    try:
        args.key = args.key.resolve(strict=True)
        sign_commit(args, *identity.groups())
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"Host signing failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
