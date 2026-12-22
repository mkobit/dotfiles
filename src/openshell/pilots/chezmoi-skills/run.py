#!/usr/bin/env python3
"""Run the read-only chezmoi-skills task in a fresh OpenShell sandbox."""

import argparse
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import uuid
from contextlib import ExitStack
from pathlib import Path

PILOT_DIR = Path(__file__).resolve().parent
OPENSHELL_ROOT = PILOT_DIR.parents[1]
IMAGE = "dotfiles-openshell-sandbox:8a19efcd"
GUEST_REPO = "/tmp/project"  # noqa: S108 - Private to the fresh sandbox.
GUEST_RESPONSE = "/sandbox/.codex-dispatch/last-message"
REVISION = "74cd324f5c48580980eef18350f8b19bebfb2286"
TREE = "409be662c71b375c9e5743c89ad10935441b17a1"
DEFAULT_CPU = "4"
DEFAULT_MEMORY = "4Gi"
CPU_PATTERN = re.compile(r"^(?P<value>\d+(?:\.\d+)?)m?$")
MEMORY_PATTERN = re.compile(r"^(?P<value>\d+(?:\.\d+)?)(?:[KMGTPE]i|[kKMGTPE])?$")

AGENT = r"""
export PATH="/sandbox/.local/bin:$PATH" CODEX_HOME=/sandbox/.codex-dispatch
umask 077
mkdir -p "$CODEX_HOME"
python3 - <<'INNER'
import base64
import datetime
import json
import os
from pathlib import Path

def segment(value):
    return base64.urlsafe_b64encode(json.dumps(value).encode()).decode().rstrip("=")

auth = {
    "auth_mode": "chatgpt",
    "OPENAI_API_KEY": None,
    "tokens": {
        "id_token": ".".join((segment({"alg": "none"}), segment({"sub": "openshell-pilot"}), "placeholder")),
        "access_token": os.environ["CODEX_AUTH_ACCESS_TOKEN"],
        "refresh_token": "unused",
        "account_id": os.environ["CODEX_ACCOUNT_ID"],
    },
    "last_refresh": datetime.datetime.now(datetime.timezone.utc).isoformat(),
}
(Path(os.environ["CODEX_HOME"]) / "auth.json").write_text(json.dumps(auth))
INNER
cd "$1"
printf '%s\n' 'Read README.md and mise.toml. State the repository purpose and its unit test command in two lines. Do not modify files.' |
    timeout 75 codex -a never exec -c 'approval_policy="never"' --sandbox danger-full-access --skip-git-repo-check --ephemeral --ignore-user-config --output-last-message "$CODEX_HOME/last-message" -
"""


def run(command, *, timeout=30, **kwargs):
    return subprocess.run(command, check=True, timeout=timeout, **kwargs)


def output(command, **kwargs):
    return run(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True, **kwargs).stdout.strip()


def login():
    codex_dir = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")).expanduser()
    try:
        auth = json.loads((codex_dir / "auth.json").read_bytes())
        tokens = auth["tokens"]
        if auth["auth_mode"] != "chatgpt" or not all(
            isinstance(tokens[key], str) and tokens[key] for key in ("access_token", "account_id")
        ):
            raise ValueError
    except (OSError, ValueError, KeyError, TypeError):  # fmt: skip
        raise ValueError("Codex requires an active ChatGPT login in its file credential store.") from None
    return tokens["access_token"], tokens["account_id"]


def profile(name):
    definition = json.loads((OPENSHELL_ROOT / "provider-profiles" / "codex-dispatch.json").read_bytes())
    definition["id"] = name
    return definition


def _validate_quantity(value, pattern, label, examples):
    candidate = value.strip()
    match = pattern.fullmatch(candidate)
    if match is None or float(match.group("value")) <= 0:
        raise ValueError(f"Invalid {label} limit {value!r} (expected e.g. {examples}).")
    return candidate


def validate_cpu(value):
    return _validate_quantity(value, CPU_PATTERN, "CPU", "500m, 1, 2.5")


def validate_memory(value):
    return _validate_quantity(value, MEMORY_PATTERN, "memory", "512Mi, 4Gi, 8G")


def _quantity_arg(validator):
    def parse(value):
        try:
            return validator(value)
        except ValueError as error:
            raise argparse.ArgumentTypeError(str(error)) from None

    return parse


def dispatch(gateway, *, cpu=DEFAULT_CPU, memory=DEFAULT_MEMORY):
    cpu = validate_cpu(cpu)
    memory = validate_memory(memory)
    access_token, account_id = login()

    name = f"codex-{uuid.uuid4().hex[:13]}"
    environment = os.environ.copy()
    for variable in ("OPENSHELL_GATEWAY_ENDPOINT", "OPENSHELL_GATEWAY_INSECURE", "CODEX_AUTH_ACCESS_TOKEN"):
        environment.pop(variable, None)

    def openshell(*command, env=environment, stdin=subprocess.DEVNULL, **kwargs):
        return run(["openshell", "--gateway", gateway, *command], env=env, stdin=stdin, **kwargs)

    def guest(*command, **kwargs):
        return openshell("sandbox", "exec", "--no-tty", "--no-login-shell", name, "--", *command, **kwargs)

    cleanup_failures = []

    def delete(resource):
        try:
            openshell(resource, "delete", name)
        except (OSError, subprocess.SubprocessError) as error:
            cleanup_failures.append(resource)
            print(f"Could not delete {resource} {name} on {gateway}. {error}", file=sys.stderr)

    results = Path(tempfile.mkdtemp(prefix="chezmoi-skills-result-"))
    print(f"Task results directory {results}", flush=True)
    with tempfile.TemporaryDirectory(dir=results) as directory:
        scratch = Path(directory)
        profile_file = scratch / "profile.json"
        profile_file.write_text(json.dumps(profile(name)))
        with ExitStack() as cleanup:
            # Schedule each deletion before its request in case the Gateway creates a resource after a client error.
            cleanup.callback(delete, "profile")
            openshell("profile", "import", "-f", str(profile_file))
            cleanup.callback(delete, "provider")
            try:
                openshell(
                    "provider",
                    "create",
                    "--name",
                    name,
                    "--type",
                    name,
                    "--credential",
                    "CODEX_AUTH_ACCESS_TOKEN",
                    env={**environment, "CODEX_AUTH_ACCESS_TOKEN": access_token},
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            except subprocess.SubprocessError:
                raise ValueError("The Gateway could not create the temporary Codex provider.") from None
            cleanup.callback(delete, "sandbox")
            openshell(
                "sandbox",
                "create",
                "--name",
                name,
                "--from",
                IMAGE,
                "--cpu",
                cpu,
                "--memory",
                memory,
                "--policy",
                str(OPENSHELL_ROOT / "policies" / "chezmoi-skills" / "task.yaml"),
                "--provider",
                name,
                "--env-from",
                "CODEX_ACCOUNT_ID",
                "--no-auto-providers",
                "--detach",
                "--",
                "sleep",
                "900",
                env={**environment, "CODEX_ACCOUNT_ID": account_id},
                timeout=180,
            )
            with (PILOT_DIR / "setup.sh").open("rb") as setup, (results / "tests.log").open("wb") as log:
                guest("sh", "-es", "--", REVISION, stdin=setup, stdout=log, stderr=subprocess.STDOUT, timeout=480)
            with (results / "agent.log").open("wb") as log:
                guest("sh", "-ec", AGENT, "sh", GUEST_REPO, stdout=log, stderr=subprocess.STDOUT, timeout=95)
            reply = guest("cat", GUEST_RESPONSE, stdout=subprocess.PIPE).stdout
            if b"mise run test" not in reply:
                raise ValueError("Codex did not identify the expected test command. See agent.log.")

            repo_git = ("git", "-C", GUEST_REPO)
            if guest(*repo_git, "rev-parse", "HEAD", stdout=subprocess.PIPE).stdout.decode().strip() != REVISION:
                raise ValueError("The guest checkout moved from the pinned revision.")
            if guest(*repo_git, "status", "--porcelain", "--untracked-files=all", stdout=subprocess.PIPE).stdout:
                raise ValueError("The guest checkout has changes.")
        if cleanup_failures:
            raise ValueError("OpenShell could not remove all task resources.")
    return REVISION


def interrupt(_signal_number, _frame):
    raise KeyboardInterrupt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gateway", default="openshell-microvm", help="Name of the existing OpenShell Gateway")
    parser.add_argument(
        "--cpu",
        default=DEFAULT_CPU,
        type=_quantity_arg(validate_cpu),
        help=f"CPU limit for the sandbox (default: {DEFAULT_CPU}; e.g. 500m, 1, 2.5)",
    )
    parser.add_argument(
        "--memory",
        default=DEFAULT_MEMORY,
        type=_quantity_arg(validate_memory),
        help=f"Memory limit for the sandbox (default: {DEFAULT_MEMORY}; e.g. 512Mi, 4Gi, 8G)",
    )
    args = parser.parse_args()
    signal.signal(signal.SIGTERM, interrupt)
    try:
        revision = dispatch(args.gateway, cpu=args.cpu, memory=args.memory)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"Task failed. {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Task interrupted.", file=sys.stderr)
        return 130
    print(f"Verified revision {revision}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
