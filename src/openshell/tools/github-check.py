#!/usr/bin/env python3
"""Run one project check from a reviewed GitHub commit in a disposable OpenShell guest."""

import argparse
import http.client
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
import uuid
from contextlib import ExitStack
from pathlib import Path
from urllib.parse import urlsplit

TOKEN_ENV = "OPENSHELL_GITHUB_READ_TOKEN"
GIT_BINARIES = ["/usr/bin/git", "/usr/local/bin/git"]
REPOSITORY = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9-]{0,38}/[a-zA-Z0-9_.-]{1,100}")
COMMIT = re.compile(r"[a-f0-9]{40}")

CHECKOUT = r"""
umask 077
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1 GIT_TERMINAL_PROMPT=0
remote=$1
expected=$2
mode=$3
shift 3
repo=/tmp/github-checkout
git init --quiet --template= "$repo"
cd "$repo"
fetch() {
    git -c credential.helper= -c http.followRedirects=false -c fetch.fsckObjects=true fetch --quiet --depth=1 --no-tags "$remote" "$expected"
}
if test "$mode" = private; then
    test -n "${GITHUB_TOKEN-}"
    askpass=$(mktemp)
    trap 'rm -f "$askpass"' EXIT
    cat > "$askpass" <<'EOF'
#!/bin/sh
case "$1" in
    Username*) printf '%s\n' x-access-token ;;
    Password*) printf '%s\n' "$GITHUB_TOKEN" ;;
    *) exit 1 ;;
esac
EOF
    chmod 700 "$askpass"
    LC_ALL=C GIT_ASKPASS="$askpass" fetch
    rm -f "$askpass"
    trap - EXIT
else
    GIT_ASKPASS=/bin/false fetch
fi
unset GITHUB_TOKEN GH_TOKEN GIT_ASKPASS
test "$(git rev-parse FETCH_HEAD)" = "$expected"
git checkout --quiet --detach FETCH_HEAD
printf 'Verified checkout %s\n' "$expected"
exec "$@"
"""


def git_endpoint(repo: str) -> dict:
    path = f"/{repo}.git"
    return {
        "host": "github.com",
        "port": 443,
        "protocol": "rest",
        "enforcement": "enforce",
        "rules": [
            {"allow": {"method": "GET", "path": f"{path}/info/refs"}},
            {"allow": {"method": "POST", "path": f"{path}/git-upload-pack"}},
        ],
    }


def provider_profile(name: str, repo: str) -> dict:
    return {
        "id": name,
        "display_name": "Repository Git read",
        "category": "source-control",
        "credentials": [
            {
                "name": "api_token",
                "env_vars": ["GITHUB_TOKEN"],
                "required": True,
                "auth_style": "bearer",
                "header_name": "Authorization",
            },
        ],
        "endpoints": [git_endpoint(repo)],
        "binaries": GIT_BINARIES,
    }


def sandbox_policy(repo: str, *, public: bool) -> dict:
    return {
        "version": 1,
        "filesystem_policy": {
            "read_only": ["/bin", "/usr", "/lib", "/lib64", "/etc", "/proc", "/dev/urandom", "/sandbox"],
            "read_write": ["/tmp", "/dev/null"],  # noqa: S108 - Private to the guest.
        },
        "landlock": {"compatibility": "hard_requirement"},
        "network_policies": (
            {
                "github_read": {
                    "name": "github-read",
                    "endpoints": [git_endpoint(repo)],
                    "binaries": [{"path": binary} for binary in GIT_BINARIES],
                },
            }
            if public
            else {}
        ),
    }


def verify_token_scope(token: str, repo: str) -> None:
    if not re.fullmatch(r"ghs_[a-zA-Z0-9_.-]+", token):
        raise ValueError(f"{TOKEN_ENV} must contain a GitHub App installation token.")
    connection = http.client.HTTPSConnection("api.github.com", timeout=15)
    try:
        connection.request(
            "GET",
            "/installation/repositories?per_page=2",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "User-Agent": "openshell-github-check",
            },
        )
        response = connection.getresponse()
        if response.status != 200:
            raise ValueError("GitHub could not verify the installation token.")
        installation = json.loads(response.read(65_536))
        repositories = installation["repositories"]
        if (
            installation["total_count"] != 1
            or len(repositories) != 1
            or repositories[0]["full_name"].casefold() != repo.casefold()
        ):
            raise ValueError("The installation token must grant access to exactly the selected repository.")
    except OSError, http.client.HTTPException, TypeError, KeyError, json.JSONDecodeError:
        raise ValueError("GitHub could not verify the installation token.") from None
    finally:
        connection.close()


def require_local_gateway(name: str, env: dict[str, str]) -> None:
    gateways = subprocess.run(
        ["openshell", "gateway", "list", "-o", "json"],
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        check=True,
        timeout=30,
    )
    for gateway in json.loads(gateways.stdout):
        if (
            gateway["name"] == name
            and gateway["type"] == "local"
            and not gateway["is_remote"]
            and urlsplit(gateway["endpoint"]).hostname in {"127.0.0.1", "::1", "localhost"}
        ):
            return
    raise ValueError("Select a named local Gateway with a loopback endpoint.")


def dispatch(args: argparse.Namespace) -> None:
    token = None if args.public else os.environ.get(TOKEN_ENV)
    if not args.public:
        if not token:
            raise ValueError(f"Set {TOKEN_ENV} or use --public for an anonymous checkout.")
        verify_token_scope(token, args.repo)
    env = os.environ.copy()
    for variable in (
        TOKEN_ENV,
        "GITHUB_TOKEN",
        "GH_TOKEN",
        "OPENSHELL_GATEWAY_ENDPOINT",
        "OPENSHELL_GATEWAY_INSECURE",
        "OPENSHELL_WORKSPACE",
    ):
        env.pop(variable, None)
    require_local_gateway(args.gateway, env)
    subprocess.run(
        ["docker", "image", "inspect", "--format", "{{.Id}}", "--", args.image],
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        check=True,
        timeout=20,
    )

    name = f"gc-{uuid.uuid4().hex[:12]}"
    client = ["openshell", "--gateway", args.gateway, "--workspace", "default"]

    def openshell(*command, run_env=env, timeout=30, **kwargs):
        return subprocess.run(
            [*client, *command], env=run_env, stdin=subprocess.DEVNULL, check=True, timeout=timeout, **kwargs
        )

    cleanup_failures = []

    def delete(resource: str) -> None:
        # Sandbox removal can return while its temporary provider is still attached.
        for attempt in range(6):
            try:
                openshell(resource, "delete", name, capture_output=True)
                return
            except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
                if isinstance(error, subprocess.CalledProcessError) and b"not found" in error.stderr.lower():
                    return
                if attempt < 5:
                    time.sleep(1)
        cleanup_failures.append(resource)
        print(f"Could not delete temporary OpenShell {resource} {name}.", file=sys.stderr)

    with tempfile.TemporaryDirectory(prefix="openshell-github-check-") as directory, ExitStack() as cleanup:
        scratch = Path(directory)
        policy = scratch / "policy.yaml"
        policy.write_text(json.dumps(sandbox_policy(args.repo, public=args.public)))
        provider_flags = []
        if token:
            profile = scratch / "profile.json"
            profile.write_text(json.dumps(provider_profile(name, args.repo)))
            cleanup.callback(delete, "profile")
            openshell("profile", "import", "--file", str(profile))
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
                    "GITHUB_TOKEN",
                    run_env={**env, "GITHUB_TOKEN": token},
                    capture_output=True,
                )
            except subprocess.SubprocessError:
                raise ValueError("Could not create the temporary GitHub provider.") from None
            provider_flags = ["--provider", name]
        cleanup.callback(delete, "sandbox")
        openshell(
            "sandbox",
            "create",
            "--name",
            name,
            "--from",
            args.image,
            "--policy",
            str(policy),
            "--no-auto-providers",
            "--no-keep",
            "--no-tty",
            *provider_flags,
            "--",
            "/bin/sh",
            "-ec",
            CHECKOUT,
            "checkout",
            f"https://github.com/{args.repo}.git",
            args.commit,
            "public" if args.public else "private",
            *args.command,
            timeout=900,
        )
    if cleanup_failures:
        raise ValueError("OpenShell could not remove all temporary resources.")


def interrupt(_signal_number, _frame):
    raise KeyboardInterrupt


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True, help="GitHub OWNER/REPO")
    parser.add_argument("--commit", required=True, help="Full reviewed commit SHA")
    parser.add_argument("--image", required=True, help="Local image with Git and the project toolchain")
    parser.add_argument("--gateway", default="openshell-microvm", help="Local OpenShell Gateway")
    parser.add_argument("--public", action="store_true", help="Use anonymous HTTPS instead of a GitHub App token")
    parser.add_argument("command", nargs=argparse.REMAINDER, help="Guest command to run after checkout")
    args = parser.parse_args()
    if not REPOSITORY.fullmatch(args.repo) or args.repo.split("/")[1] in {".", ".."}:
        parser.error("--repo must be a GitHub OWNER/REPO")
    if not COMMIT.fullmatch(args.commit):
        parser.error("--commit must be a full 40-character commit SHA")
    if args.command[:1] == ["--"]:
        args.command = args.command[1:]
    if not args.command:
        parser.error("supply a guest command after --")
    signal.signal(signal.SIGTERM, interrupt)
    try:
        dispatch(args)
    except subprocess.CalledProcessError as error:
        print(f"A required command failed with exit code {error.returncode}.", file=sys.stderr)
        return error.returncode if 0 < error.returncode < 256 else 1
    except subprocess.TimeoutExpired:
        print("A required command timed out.", file=sys.stderr)
        return 1
    except (OSError, ValueError) as error:
        print(f"GitHub check failed. {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("GitHub check interrupted.", file=sys.stderr)
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
