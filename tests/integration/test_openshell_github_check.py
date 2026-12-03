"""Tests for the GitHub checkout runner's host command and credential boundaries."""

import importlib.util
import io
import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "src/openshell/tools/github-check.py"
SPEC = importlib.util.spec_from_file_location("openshell_github_check", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
runner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runner)

REPO = "example/reviewed"
COMMIT = "0123456789abcdef0123456789abcdef01234567"
TOKEN = "ghs_test.example"
GIT_RULES = [
    {"allow": {"method": "GET", "path": "/example/reviewed.git/info/refs"}},
    {"allow": {"method": "POST", "path": "/example/reviewed.git/git-upload-pack"}},
]


class InstallationConnection:
    def __init__(self, repositories: list[str]) -> None:
        self.repositories = repositories
        self.requests = []

    def request(self, method: str, path: str, headers: dict) -> None:
        self.requests.append((method, path, headers))

    def getresponse(self):
        names = [{"full_name": repo} for repo in self.repositories]
        response = io.BytesIO(json.dumps({"total_count": len(names), "repositories": names}).encode())
        response.status = 200
        return response

    def close(self) -> None:
        pass


@pytest.fixture
def harness(monkeypatch):
    calls = []

    def run(argv, *, env, **kwargs):
        config = None
        for option in ("--file", "--policy"):
            if option in argv:
                config = json.loads(Path(argv[argv.index(option) + 1]).read_bytes())
        calls.append((argv, env, config))
        if argv == ["openshell", "gateway", "list", "-o", "json"]:
            return subprocess.CompletedProcess(
                argv,
                0,
                stdout=b'[{"name":"openshell-microvm","type":"local","is_remote":false,"endpoint":"https://127.0.0.1:17671"}]',
            )
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(runner.subprocess, "run", run)
    monkeypatch.setattr(runner.signal, "signal", lambda *_args: None)
    monkeypatch.delenv("OPENSHELL_GITHUB_READ_TOKEN", raising=False)
    monkeypatch.setenv("GH_TOKEN", "unrelated-host-login")
    monkeypatch.setenv("OPENSHELL_GATEWAY_ENDPOINT", "https://unrelated.example")

    def invoke(*flags: str, repo: str = REPO) -> int:
        monkeypatch.setattr(
            sys,
            "argv",
            [
                str(SCRIPT),
                "--repo",
                repo,
                "--commit",
                COMMIT,
                "--image",
                "local:reviewed",
                *flags,
                "--",
                "make",
                "test",
            ],
        )
        return runner.main()

    return invoke, calls


def test_anonymous_checkout_uses_only_the_approved_git_routes(harness) -> None:
    invoke, calls = harness
    assert invoke("--public") == 0
    create = next((argv, config) for argv, _, config in calls if "create" in argv)
    argv, policy = create
    assert "--provider" not in argv
    assert "--no-auto-providers" in argv
    assert "--no-keep" in argv
    assert argv[-5:] == [f"https://github.com/{REPO}.git", COMMIT, "public", "make", "test"]
    assert policy["network_policies"]["github_read"]["endpoints"][0]["rules"] == GIT_RULES
    assert policy["network_policies"]["github_read"]["binaries"] == [
        {"path": "/usr/bin/git"},
        {"path": "/usr/local/bin/git"},
    ]
    assert all("GH_TOKEN" not in env and "OPENSHELL_GATEWAY_ENDPOINT" not in env for _, env, _ in calls)


def test_private_checkout_scopes_provider_and_cleans_resources(harness, monkeypatch, capsys) -> None:
    invoke, calls = harness
    connection = InstallationConnection([REPO])

    def connect(host, timeout):
        assert host == "api.github.com"
        return connection

    monkeypatch.setattr(runner.http.client, "HTTPSConnection", connect)
    monkeypatch.setenv("OPENSHELL_GITHUB_READ_TOKEN", TOKEN)
    assert invoke() == 0
    method, path, headers = connection.requests[0]
    assert (method, path) == ("GET", "/installation/repositories?per_page=2")
    assert headers["Authorization"] == f"Bearer {TOKEN}"
    profile = next(config for argv, _, config in calls if "import" in argv)
    assert len(profile["endpoints"]) == 1
    assert profile["endpoints"][0]["host"] == "github.com"
    assert profile["endpoints"][0]["rules"] == GIT_RULES
    assert [env["GITHUB_TOKEN"] for _, env, _ in calls if "GITHUB_TOKEN" in env] == [TOKEN]
    sandbox = next((argv, policy) for argv, _, policy in calls if "--policy" in argv)
    argv, policy = sandbox
    assert argv[argv.index("--provider") + 1] == argv[argv.index("--name") + 1]
    assert policy["network_policies"] == {}
    name = argv[argv.index("--name") + 1]
    assert [argv[-3:] for argv, _, _ in calls if "delete" in argv] == [
        ["sandbox", "delete", name],
        ["provider", "delete", name],
        ["profile", "delete", name],
    ]
    out, err = capsys.readouterr()
    assert TOKEN not in out + err
    assert all(TOKEN not in str(argv) + str(config) for argv, _, config in calls)


@pytest.mark.parametrize("repositories", [[], ["example/other"], [REPO, "example/other"]])
def test_private_checkout_rejects_wrong_or_broad_tokens(harness, monkeypatch, repositories) -> None:
    invoke, calls = harness
    monkeypatch.setenv("OPENSHELL_GITHUB_READ_TOKEN", TOKEN)
    monkeypatch.setattr(
        runner.http.client, "HTTPSConnection", lambda *_args, **_kwargs: InstallationConnection(repositories)
    )
    assert invoke() == 1
    assert calls == []


def test_private_checkout_requires_explicit_token(harness, capsys) -> None:
    invoke, calls = harness
    assert invoke() == 1
    assert calls == []
    assert "Set OPENSHELL_GITHUB_READ_TOKEN" in capsys.readouterr().err


@pytest.mark.parametrize(
    "repo", ["https://github.com/example/reviewed", "example/reviewed*", "example/..", "example/x/y"]
)
def test_repository_rejects_urls_and_patterns(harness, repo) -> None:
    invoke, calls = harness
    with pytest.raises(SystemExit, match="2"):
        invoke("--public", repo=repo)
    assert calls == []
