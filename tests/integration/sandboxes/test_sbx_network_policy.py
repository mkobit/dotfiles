"""Check that the SBX network policy script converges on deny-all plus the declared hosts."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from chezmoi_cli import ChezmoiCli

REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPT = REPO_ROOT / "src/chezmoi/.chezmoiscripts/005_sbx/run_after_04_setup-network-policy.py.tmpl"

# A small stateful stand-in for `sbx policy`. The state file is absent until a preset is set.
FAKE_SBX = """\
import json, os, sys
from pathlib import Path

state = Path(os.environ["SBX_TEST_STATE"])
args = [arg for arg in sys.argv[1:] if arg != "--no-input"]
if os.environ.get("SBX_TEST_DOWN"):
    sys.exit("error: daemon unavailable")
if args[:2] == ["policy", "init"]:
    if state.exists():
        sys.exit("error: global network policy is already initialized")
    state.write_text("[]")
    sys.exit(0)
rules = json.loads(state.read_text())
if args[:2] == ["policy", "ls"]:
    print(json.dumps({"rules": rules}))
elif args[:3] == ["policy", "rm", "network"]:
    if "--force" not in args:
        sys.exit("error: prompts are disabled by --no-input")
    rule_id = args[args.index("--id") + 1]
    state.write_text(json.dumps([rule for rule in rules if rule["id"] != rule_id]))
elif args[:3] == ["policy", "allow", "network"]:
    rules.append({
        "id": f"added-{args[3]}", "scope": "global", "resource_type": "network", "decision": "allow",
        "resources": [args[3]], "editable": True, "actions": ["net:connect:tcp"],
    })
    state.write_text(json.dumps(rules))
else:
    sys.exit(f"unexpected: {args}")
"""


def _rule(rule_id: str, *resources: str, **overrides) -> dict:
    return {
        "id": rule_id,
        "scope": "global",
        "resource_type": "network",
        "decision": "allow",
        "resources": list(resources),
        "editable": True,
        "actions": ["net:connect:tcp"],
        **overrides,
    }


FILESYSTEM = _rule("fs", "**", resource_type="filesystem:read", actions=["fs:read"])
FALLBACK = _rule("default-deny-all", "**", decision="deny", editable=False)
KIT = _rule("kit", "api.example.com:443", scope="sandbox:worker", editable=False)
SANDBOX = _rule("scoped", "localhost:1234", scope="sandbox:worker")
KEPT = [FILESYSTEM, FALLBACK, KIT, SANDBOX]


def _render(global_allow: dict[str, str], destination: Path, method: str = "github_releases") -> str:
    result = (
        ChezmoiCli(config="/dev/null", config_format="toml", source=REPO_ROOT, destination=destination)
        .execute_template(
            file=SCRIPT,
            override_data={
                "local": {"bin": {"sbx": {"installation_method": method}}},
                "ai": {"agents": {"sandboxes": {"sbx": {"policy": {"global_allow": global_allow}}}}},
            },
        )
        .run()
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


@pytest.fixture
def apply_policy(tmp_path: Path):
    state = tmp_path / "state.json"
    fake = tmp_path / ".local/bin/sbx"
    fake.parent.mkdir(parents=True)
    fake.write_text(f"#!{sys.executable}\n{FAKE_SBX}", encoding="utf-8")
    fake.chmod(0o755)

    def apply(rules: list[dict] | None = None, allow: dict[str, str] | None = None, **env: str):
        if rules is not None:
            state.write_text(json.dumps(rules))
        result = subprocess.run(
            [sys.executable, "-"],
            input=_render(allow or {}, tmp_path),
            env={**os.environ, "SBX_TEST_STATE": str(state), **env},
            capture_output=True,
            check=False,
            text=True,
            timeout=30,
        )
        return result, json.loads(state.read_text()) if state.exists() else None

    return apply


@pytest.mark.parametrize(
    "undeclared",
    [
        _rule("default-ai-services", "api.openai.com:443", "chatgpt.com:443"),
        _rule("allow-all", "**"),
        _rule("approved", "example.com:443"),
        _rule("denied", "example.com", decision="deny"),
        _rule("udp", "example.com", actions=["net:connect:udp"]),
        _rule("http", "example.com", resource_type="http", actions=["http:request:get"]),
    ],
    ids=lambda rule: rule["id"],
)
def test_removes_undeclared_global_rules_and_keeps_all_others(apply_policy, undeclared: dict) -> None:
    result, rules = apply_policy([undeclared, *KEPT])
    assert result.returncode == 0, result.stderr
    assert rules == KEPT


def test_adds_declared_hosts_and_second_run_changes_nothing(apply_policy) -> None:
    allow = {"mirror": "mirror.example.com:443", "kept": "kept.example.com"}
    kept = _rule("kept", "kept.example.com")
    result, rules = apply_policy([kept, _rule("other", "other.example.com"), *KEPT], allow)
    assert result.returncode == 0, result.stderr
    assert kept in rules
    global_hosts = [
        host
        for rule in rules
        if rule["scope"] == "global" and rule["editable"] and rule["resource_type"] == "network"
        for host in rule["resources"]
    ]
    assert sorted(global_hosts) == sorted(allow.values())

    again, unchanged = apply_policy(allow=allow)
    assert again.returncode == 0, again.stderr
    assert again.stdout == ""
    assert unchanged == rules


def test_initializes_a_new_machine(apply_policy) -> None:
    result, rules = apply_policy()
    assert result.returncode == 0, result.stderr
    assert rules == []


def test_warns_and_continues_when_the_daemon_is_unavailable(apply_policy) -> None:
    result, rules = apply_policy([_rule("approved", "example.com")], SBX_TEST_DOWN="1")
    assert result.returncode == 0
    assert "Skipping SBX network policy" in result.stderr
    assert [rule["id"] for rule in rules] == ["approved"]


def test_renders_nothing_when_sbx_is_disabled(tmp_path: Path) -> None:
    assert _render({}, tmp_path, method="none") == ""
