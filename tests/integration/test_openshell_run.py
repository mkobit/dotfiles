"""Unit tests for the standalone openshell-run host kickoff CLI."""

import importlib.machinery
import importlib.util
import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "src" / "chezmoi" / "dot_local" / "bin" / "executable_openshell-run"
OPENSHELL_ROOT = REPO_ROOT / "src" / "openshell"
CODEX_PROVIDER_PROFILE = OPENSHELL_ROOT / "provider-profiles" / "codex-dispatch.json"

VALID_REPO = "mkobit/example-repo"
VALID_COMMIT = "0123456789abcdef0123456789abcdef01234567"

LOADER = importlib.machinery.SourceFileLoader("openshell_run", str(SCRIPT))
SPEC = importlib.util.spec_from_file_location("openshell_run", SCRIPT, loader=LOADER)
assert SPEC is not None and SPEC.loader is not None
openshell_run = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(openshell_run)


MISE_LOCK_FIXTURE = """# @generated
lockfile_version = 1

[[tools.bun]]
version = "1.4.5"
backend = "core:bun"

[tools.bun."platforms.linux-x64"]
checksum = "sha256:94559b3b528995a49452f9f2404cec74f2efd7d06e0a000a8cd214b02c3666eb"
url = "https://github.com/oven-sh/bun/releases/download/bun-v1.4.5/bun-linux-x64.zip"

[tools.bun."platforms.linux-arm64"]
checksum = "sha256:18656a3bf0ea5641f5796ae4213b75255579a70a0fded2f337933785568cdf84"
url = "https://github.com/oven-sh/bun/releases/download/bun-v1.4.5/bun-linux-aarch64.zip"

[[tools."github:gastownhall/beads"]]
version = "1.3.2"
backend = "github:gastownhall/beads"

[tools."github:gastownhall/beads"."platforms.linux-x64"]
checksum = "sha256:c6ea3281f6ff82628351b2d0967c9eb85862c8a0ec0ebc24e63e645c8b02462e"
url = "https://github.com/gastownhall/beads/releases/download/v1.3.2/beads_1.3.2_linux_amd64.tar.gz"
url_api = "https://api.github.com/repos/gastownhall/beads/releases/assets/670845745"
"""


def _write_executable(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8")
    path.chmod(0o755)


def test_executable_openshell_run_is_executable_with_python3_shebang() -> None:
    mode = SCRIPT.stat().st_mode
    assert mode & stat.S_IXUSR
    assert SCRIPT.read_text(encoding="utf-8").splitlines()[0] == "#!/usr/bin/env python3"


def test_build_policy_yaml_without_mise_lock() -> None:
    policy_text = openshell_run.build_policy_yaml(VALID_REPO)
    policy = yaml.safe_load(policy_text)

    assert policy["version"] == 1
    assert policy["filesystem_policy"]["read_only"] == [
        "/bin",
        "/usr",
        "/lib",
        "/proc",
        "/dev/urandom",
        "/etc",
        "/var/log",
        "/sandbox",
    ]
    assert policy["filesystem_policy"]["read_write"] == [
        "/sandbox/.codex-dispatch",
        "/tmp",
        "/dev/null",
    ]
    assert policy["landlock"] == {"compatibility": "hard_requirement"}

    clone = policy["network_policies"]["project_clone"]
    assert clone["binaries"] == [{"path": "/usr/bin/git"}]
    assert clone["endpoints"] == [
        {
            "host": "github.com",
            "port": 443,
            "protocol": "rest",
            "enforcement": "enforce",
            "rules": [
                {"allow": {"method": "GET", "path": f"/{VALID_REPO}.git/info/refs*"}},
                {"allow": {"method": "POST", "path": f"/{VALID_REPO}.git/git-upload-pack"}},
            ],
        }
    ]

    packages = policy["network_policies"]["project_packages"]
    assert packages["binaries"] == [{"path": "/sandbox/.local/bin/mise"}]
    assert [endpoint["host"] for endpoint in packages["endpoints"]] == [
        "mise.jdx.dev",
        "release-assets.githubusercontent.com",
        "registry.npmjs.org",
    ]


def test_build_policy_yaml_disables_npm_when_requested() -> None:
    policy = yaml.safe_load(openshell_run.build_policy_yaml(VALID_REPO, allow_npm=False))
    hosts = [endpoint["host"] for endpoint in policy["network_policies"]["project_packages"]["endpoints"]]
    assert hosts == ["mise.jdx.dev", "release-assets.githubusercontent.com"]


def test_build_policy_yaml_with_mise_lock_extracts_pinned_urls_and_binaries(tmp_path: Path) -> None:
    lock_file = tmp_path / ".mise" / "mise.lock"
    lock_file.parent.mkdir(parents=True)
    lock_file.write_text(MISE_LOCK_FIXTURE, encoding="utf-8")

    policy = yaml.safe_load(openshell_run.build_policy_yaml(VALID_REPO, mise_lock_path=lock_file))
    packages = policy["network_policies"]["project_packages"]
    endpoints = {endpoint["host"]: endpoint["rules"] for endpoint in packages["endpoints"]}

    assert endpoints["mise.jdx.dev"] == [{"allow": {"method": "GET", "path": "/**"}}]
    assert endpoints["release-assets.githubusercontent.com"] == [{"allow": {"method": "GET", "path": "/**"}}]
    assert endpoints["registry.npmjs.org"] == [{"allow": {"method": "GET", "path": "/**"}}]
    assert endpoints["github.com"] == [
        {"allow": {"method": "GET", "path": "/gastownhall/beads/releases/download/v1.3.2/**"}},
        {"allow": {"method": "GET", "path": "/oven-sh/bun/releases/download/bun-v1.4.5/**"}},
    ]
    assert endpoints["api.github.com"] == [
        {"allow": {"method": "GET", "path": "/repos/gastownhall/beads/releases/**"}},
        {"allow": {"method": "GET", "path": "/repos/oven-sh/bun/releases/**"}},
    ]
    assert packages["binaries"] == [
        {"path": "/sandbox/.local/bin/mise"},
        {"path": "/tmp/project-mise/installs/bun/1.4.5/bin/bun"},
    ]


@pytest.mark.parametrize(
    ("flag", "bad_value"),
    [
        ("--repo", "https://github.com/mkobit/dotfiles"),
        ("--repo", "mkobit/dotfiles*"),
        ("--repo", "mkobit/.."),
        ("--repo", "mkobit/a/b"),
        ("--repo", "mkobit/"),
        ("--commit", "0123456"),
        ("--commit", "0123456789ABCDEF0123456789ABCDEF01234567"),
        ("--commit", "g" * 40),
        ("--cpu", ""),
        ("--cpu", "0"),
        ("--cpu", "-1"),
        ("--cpu", "abc"),
        ("--memory", ""),
        ("--memory", "0Gi"),
        ("--memory", "-4Gi"),
        ("--memory", "4XB"),
    ],
)
def test_cli_rejects_invalid_arguments(flag: str, bad_value: str) -> None:
    base = {
        "--repo": VALID_REPO,
        "--commit": VALID_COMMIT,
        "--cpu": "4",
        "--memory": "4Gi",
    }
    base[flag] = bad_value
    argv = [sys.executable, str(SCRIPT)]
    for key, value in base.items():
        argv.extend([key, value])

    result = subprocess.run(argv, capture_output=True, check=False, text=True, timeout=15)
    assert result.returncode == 2
    assert result.stderr.strip()


def test_cli_rejects_prompt_in_interactive_mode() -> None:
    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--repo",
            VALID_REPO,
            "--commit",
            VALID_COMMIT,
            "--mode",
            "interactive",
            "--prompt",
            "hello",
        ],
        capture_output=True,
        check=False,
        text=True,
        timeout=15,
    )
    assert result.returncode == 2
    assert "codex mode" in result.stderr


def _setup_stub_env(tmp_path: Path, *, agent_exit_code: int = 0) -> tuple[dict[str, str], Path, Path]:
    codex_home = tmp_path / "codex-home"
    codex_home.mkdir()
    (codex_home / "auth.json").write_text(
        json.dumps(
            {
                "auth_mode": "chatgpt",
                "tokens": {
                    "access_token": "test-access-token",
                    "account_id": "test-account-id",
                },
            }
        ),
        encoding="utf-8",
    )

    signing_key = tmp_path / "signing_key"
    signing_key.write_text("unused-key", encoding="utf-8")

    capture_dir = tmp_path / "captured"
    capture_dir.mkdir()
    results_dir = tmp_path / "results"

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _write_executable(
        bin_dir / "git",
        f"""#!/bin/sh
case "$*" in
  *"user.signingkey"*) echo '{signing_key}' ;;
  *"user.name"*) echo 'Test User' ;;
  *"user.email"*) echo 'test@example.invalid' ;;
  *) exit 0 ;;
esac
""",
    )
    _write_executable(
        bin_dir / "ssh-keygen",
        "#!/bin/sh\necho 'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAItest'\n",
    )
    _write_executable(
        bin_dir / "openshell",
        f"""#!{sys.executable}
import json
import shutil
import sys
from pathlib import Path

args = sys.argv[1:]
capture = Path({str(capture_dir)!r})
calls_file = capture / "calls.jsonl"
with calls_file.open("a", encoding="utf-8") as handle:
    handle.write(json.dumps(args) + "\\n")

if args[:4] == ["--gateway", "test-gw", "profile", "import"]:
    shutil.copy2(args[args.index("-f") + 1], capture / "profile.json")
elif args[:4] == ["--gateway", "test-gw", "sandbox", "create"]:
    (capture / "sandbox_create_args.json").write_text(json.dumps(args), encoding="utf-8")
    shutil.copy2(args[args.index("--policy") + 1], capture / "policy.yaml")
elif "--" in args:
    cmd = args[args.index("--") + 1 :]
    if cmd[:2] == ["sh", "-es"]:
        (capture / "setup.sh").write_text(sys.stdin.read(), encoding="utf-8")
        (capture / "setup_args.json").write_text(json.dumps(cmd[2:]), encoding="utf-8")
    elif cmd[:2] == ["sh", "-ec"]:
        (capture / "agent.sh").write_text(cmd[2], encoding="utf-8")
        (capture / "agent_prompt.txt").write_text(sys.stdin.read(), encoding="utf-8")
        sys.exit({agent_exit_code})
    elif cmd == ["cat", "/sandbox/.codex-dispatch/last-message"]:
        sys.stdout.write("Summary from guest codex\\n")
""",
    )

    env = {
        **os.environ,
        "PATH": f"{bin_dir}:/usr/bin:/bin",
        "CODEX_HOME": str(codex_home),
        "OPENSHELL_GATEWAY_ENDPOINT": "https://stale.example.invalid",
        "OPENSHELL_GATEWAY_INSECURE": "1",
        "CODEX_AUTH_ACCESS_TOKEN": "stale-token",
    }
    return env, capture_dir, results_dir


def test_stubbed_codex_dispatch_flow_and_cleanup(tmp_path: Path) -> None:
    env, capture_dir, results_dir = _setup_stub_env(tmp_path)
    lock_file = tmp_path / "mise.lock"
    lock_file.write_text(MISE_LOCK_FIXTURE, encoding="utf-8")
    prompt_file = tmp_path / "prompt.txt"
    prompt_file.write_text("Run checks and report status.\n", encoding="utf-8")

    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--repo",
            VALID_REPO,
            "--commit",
            VALID_COMMIT,
            "--gateway",
            "test-gw",
            "--image",
            "custom-image:1234",
            "--cpu",
            "2.5",
            "--memory",
            "8Gi",
            "--mise-lock",
            str(lock_file),
            "--provider",
            "github-writer",
            "--prompt-file",
            str(prompt_file),
            "--openshell-root",
            str(OPENSHELL_ROOT),
            "--results-dir",
            str(results_dir),
        ],
        capture_output=True,
        check=False,
        env=env,
        text=True,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr

    create_args = json.loads((capture_dir / "sandbox_create_args.json").read_text(encoding="utf-8"))
    assert create_args[create_args.index("--from") + 1] == "custom-image:1234"
    assert create_args[create_args.index("--cpu") + 1] == "2.5"
    assert create_args[create_args.index("--memory") + 1] == "8Gi"
    assert "--no-auto-providers" in create_args
    assert "--detach" in create_args
    assert "--env-from" in create_args

    sandbox_name = create_args[create_args.index("--name") + 1]
    assert sandbox_name.startswith("codex-")
    assert len(sandbox_name) <= 19

    provider_indices = [i for i, token in enumerate(create_args) if token == "--provider"]
    attached_providers = [create_args[i + 1] for i in provider_indices]
    assert attached_providers == [sandbox_name, "github-writer"]

    imported_profile = json.loads((capture_dir / "profile.json").read_text(encoding="utf-8"))
    expected_profile = json.loads(CODEX_PROVIDER_PROFILE.read_text(encoding="utf-8"))
    assert imported_profile["id"] == sandbox_name
    assert imported_profile["endpoints"] == expected_profile["endpoints"]

    policy = yaml.safe_load((capture_dir / "policy.yaml").read_text(encoding="utf-8"))
    assert "/sandbox/.codex-dispatch" in policy["filesystem_policy"]["read_write"]
    assert policy["network_policies"]["project_packages"]["binaries"] == [
        {"path": "/sandbox/.local/bin/mise"},
        {"path": "/tmp/project-mise/installs/bun/1.4.5/bin/bun"},
    ]

    setup_script = (capture_dir / "setup.sh").read_text(encoding="utf-8")
    setup_args = json.loads((capture_dir / "setup_args.json").read_text(encoding="utf-8"))
    assert setup_args == ["--", f"https://github.com/{VALID_REPO}.git", VALID_COMMIT]
    assert 'export MISE_JOBS="${MISE_JOBS:-2}"' in setup_script
    assert "mise trust" in setup_script
    assert "mise install" in setup_script
    assert "if [ -f bun.lock ]; then" in setup_script
    assert "mise exec -- bun install --frozen-lockfile" in setup_script

    agent_script = (capture_dir / "agent.sh").read_text(encoding="utf-8")
    assert "CODEX_HOME=/sandbox/.codex-dispatch" in agent_script
    assert (
        "codex -a never exec --sandbox danger-full-access --skip-git-repo-check "
        "--ephemeral --ignore-user-config --output-last-message /sandbox/.codex-dispatch/last-message -"
    ) in agent_script
    assert (capture_dir / "agent_prompt.txt").read_text(encoding="utf-8") == "Run checks and report status.\n"
    assert (results_dir / "last-message").read_text(encoding="utf-8") == "Summary from guest codex\n"

    calls = [json.loads(line) for line in (capture_dir / "calls.jsonl").read_text(encoding="utf-8").splitlines()]
    deletes = [call[2:] for call in calls if len(call) >= 4 and call[3] == "delete"]
    assert deletes == [
        ["sandbox", "delete", sandbox_name],
        ["provider", "delete", sandbox_name],
        ["profile", "delete", sandbox_name],
    ]


def test_stubbed_codex_dispatch_cleans_up_on_agent_failure(tmp_path: Path) -> None:
    env, capture_dir, results_dir = _setup_stub_env(tmp_path, agent_exit_code=1)
    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--repo",
            VALID_REPO,
            "--commit",
            VALID_COMMIT,
            "--gateway",
            "test-gw",
            "--openshell-root",
            str(OPENSHELL_ROOT),
            "--results-dir",
            str(results_dir),
        ],
        capture_output=True,
        check=False,
        env=env,
        text=True,
        timeout=20,
    )
    assert result.returncode == 1

    create_args = json.loads((capture_dir / "sandbox_create_args.json").read_text(encoding="utf-8"))
    sandbox_name = create_args[create_args.index("--name") + 1]
    calls = [json.loads(line) for line in (capture_dir / "calls.jsonl").read_text(encoding="utf-8").splitlines()]
    deletes = [call[2:] for call in calls if len(call) >= 4 and call[3] == "delete"]
    assert deletes == [
        ["sandbox", "delete", sandbox_name],
        ["provider", "delete", sandbox_name],
        ["profile", "delete", sandbox_name],
    ]


def test_stubbed_interactive_mode_and_sign_session(tmp_path: Path) -> None:
    env, capture_dir, results_dir = _setup_stub_env(tmp_path)
    fake_openshell_root = tmp_path / "openshell-root"
    tools_dir = fake_openshell_root / "tools"
    tools_dir.mkdir(parents=True)
    _write_executable(
        tools_dir / "sign-commit.py",
        f"""#!{sys.executable}
import json
import signal
import sys
import time
from pathlib import Path

Path({str(capture_dir / "signer_args.json")!r}).write_text(json.dumps(sys.argv[1:]), encoding="utf-8")
running = True

def stop(_sig, _frame):
    global running
    running = False

signal.signal(signal.SIGTERM, stop)
print("Ready for session commit signing in stub:/tmp/project (up to 10 commits)", flush=True)
while running:
    time.sleep(0.05)
""",
    )

    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--repo",
            VALID_REPO,
            "--commit",
            VALID_COMMIT,
            "--mode",
            "interactive",
            "--gateway",
            "test-gw",
            "--provider",
            "github-writer",
            "--sign-session",
            "--openshell-root",
            str(fake_openshell_root),
            "--results-dir",
            str(results_dir),
        ],
        capture_output=True,
        check=False,
        env=env,
        text=True,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr

    create_args = json.loads((capture_dir / "sandbox_create_args.json").read_text(encoding="utf-8"))
    sandbox_name = create_args[create_args.index("--name") + 1]
    assert sandbox_name.startswith("osrun-")
    assert create_args[create_args.index("--provider") + 1] == "github-writer"
    assert "--env-from" not in create_args
    assert not (capture_dir / "profile.json").exists()

    signer_args = json.loads((capture_dir / "signer_args.json").read_text(encoding="utf-8"))
    assert "--session" in signer_args
    assert signer_args[signer_args.index("--repo") + 1] == "/tmp/project"
    assert signer_args[signer_args.index("--sandbox") + 1] == sandbox_name

    calls = [json.loads(line) for line in (capture_dir / "calls.jsonl").read_text(encoding="utf-8").splitlines()]
    assert any("--tty" in call and "--workdir" in call and "/usr/bin/zsh" in call for call in calls)
    deletes = [call[2:] for call in calls if len(call) >= 4 and call[3] == "delete"]
    assert deletes == [["sandbox", "delete", sandbox_name]]
