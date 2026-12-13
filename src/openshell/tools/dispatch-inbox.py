#!/usr/bin/env python3
"""Pass task data from Sol to a reviewed OpenShell host dispatcher."""

import argparse
import fcntl
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

from dispatch import CONFIG, project_for, read

INBOX = Path.home() / ".local/share/chezmoi/.scratch/dispatch-inbox"
STATE = Path.home() / ".local/state/openshell-dispatch"
REQUEST_ID = re.compile(r"od-[0-9a-f]{12}")
NAME = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}")
MAX_REQUEST = 24_000


def validate(request):
    if not isinstance(request, dict) or request.keys() != {"project", "issue", "objective"}:
        raise ValueError("Expected only project, issue, and objective")
    if any(not isinstance(value, str) for value in request.values()):
        raise ValueError("Request fields must be strings")
    if not NAME.fullmatch(request["issue"]) or not NAME.fullmatch(request["project"]):
        raise ValueError("Invalid project or issue")
    if not 0 < len(request["objective"].strip()) <= 4000 or "\0" in request["objective"]:
        raise ValueError("Invalid objective")
    return request


def submit(project, issue, objective):
    request = validate({"project": project, "issue": issue, "objective": objective})
    request_id = "od-" + uuid.uuid4().hex[:12]
    INBOX.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile(dir=INBOX) as temporary:
        temporary.write(json.dumps(request, ensure_ascii=False).encode())
        temporary.flush()
        os.fsync(temporary.fileno())
        os.link(temporary.name, INBOX / f"{request_id}.json")
    print(request_id)


def collect(directory_fd, filename):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(filename, flags, dir_fd=directory_fd), "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError("Request is not a regular file")
        payload = stream.read(MAX_REQUEST + 1)
    if len(payload) > MAX_REQUEST:
        raise ValueError("Request is too large")
    return validate(json.loads(payload, object_pairs_hook=unique_fields))


def unique_fields(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate request field")
    return result


def consume_one(directory_fd, filename):
    request_id = filename.removesuffix(".json")
    if not filename.endswith(".json") or not REQUEST_ID.fullmatch(request_id):
        return False
    receipt = STATE / "inbox-receipts" / request_id
    try:
        receipt.touch(mode=0o600, exist_ok=False)
    except FileExistsError:
        return False
    receipt.write_text("claimed\n")
    try:
        request = collect(directory_fd, filename)
        dispatcher = Path(__file__).resolve().with_name("dispatch.py")
        result = subprocess.run(
            [
                sys.executable,
                str(dispatcher),
                "submit",
                "--run",
                "--project=" + request["project"],
                "--issue=" + request["issue"],
                "--objective=" + request["objective"],
                "--request-id=" + request_id,
            ],
            check=False,
            timeout=4500,
            stdin=subprocess.DEVNULL,
        )
        receipt.write_text("processed\n" if not result.returncode else f"failed ({result.returncode})\n")
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        receipt.write_text(f"failed: {error}\n")
    return True


def consume():
    (STATE / "inbox-receipts").mkdir(parents=True, exist_ok=True, mode=0o700)
    with (STATE / "inbox.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        directory = os.open(INBOX, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            for filename in sorted(os.listdir(directory)):  # noqa: PTH208 - Use the verified directory descriptor.
                if consume_one(directory, filename):
                    break
        finally:
            os.close(directory)


def list_requests():
    for entry in sorted(INBOX.glob("od-*.json")):
        request_id = entry.stem
        if not REQUEST_ID.fullmatch(request_id):
            continue
        status = STATE / request_id / "status.json"
        receipt = STATE / "inbox-receipts" / request_id
        if status.is_file():
            state, evidence = read(status)["state"], status
        elif receipt.is_file():
            state = "running" if receipt.read_text().strip() == "claimed" else "failed"
            evidence = receipt
        else:
            state, evidence = "queued", entry
        print(request_id, state, evidence.as_uri())


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    add = commands.add_parser("submit")
    add.add_argument("--project")
    add.add_argument("--issue", required=True)
    add.add_argument("--objective", required=True)
    commands.add_parser("list")
    commands.add_parser("consume")
    args = parser.parse_args()
    if args.command == "submit":
        project = args.project or project_for(args, read(CONFIG))
        submit(project, args.issue, args.objective)
    elif args.command == "list":
        list_requests()
    else:
        consume()


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as error:
        sys.exit(f"dispatch inbox: {error}")
