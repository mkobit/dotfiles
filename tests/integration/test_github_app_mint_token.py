"""Black-box integration tests for the github-app-mint-token host helper."""

from __future__ import annotations

import base64
import json
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

HELPER_PATH = (
    Path(__file__).resolve().parents[2] / "src" / "chezmoi" / "dot_local" / "bin" / "executable_github-app-mint-token"
)
TEST_CLIENT_ID = "Iv23liTestClientId"
TEST_INSTALLATION_ID = "190731544"
TEST_REPO_ID = 987654321
TEST_TOKEN = "ghs_test_ephemeral_token_0123456789"


def _b64url_decode(segment: str) -> bytes:
    padding = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + padding)


def _verify_rs256_jwt(jwt_token: str, public_key_path: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    parts = jwt_token.split(".")
    assert len(parts) == 3, f"Expected 3 JWT parts, got {len(parts)}"
    header = json.loads(_b64url_decode(parts[0]))
    payload = json.loads(_b64url_decode(parts[1]))
    signature = _b64url_decode(parts[2])

    sig_path = public_key_path.with_suffix(".sig")
    sig_path.write_bytes(signature)
    try:
        verify = subprocess.run(
            ["openssl", "dgst", "-sha256", "-verify", str(public_key_path), "-signature", str(sig_path)],
            input=f"{parts[0]}.{parts[1]}".encode("ascii"),
            capture_output=True,
            check=False,
            timeout=15,
        )
    finally:
        sig_path.unlink(missing_ok=True)
    assert verify.returncode == 0, f"JWT signature verification failed: {verify.stderr.decode()}"
    return header, payload


class _MockGitHubServer:
    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.token_status: int = 201
        self.token_response: dict[str, Any] = {"token": TEST_TOKEN}
        self.repo_id: int = TEST_REPO_ID

        parent = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                parent.requests.append(
                    {
                        "method": "GET",
                        "path": self.path,
                        "headers": dict(self.headers),
                        "body": None,
                    }
                )
                if self.path == "/repos/mkobit/dotfiles":
                    payload = json.dumps({"id": parent.repo_id, "full_name": "mkobit/dotfiles"}).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)
                    return
                self.send_response(404)
                self.end_headers()

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                raw_body = self.rfile.read(length) if length else b""
                parsed_body = json.loads(raw_body.decode("utf-8")) if raw_body else None
                parent.requests.append(
                    {
                        "method": "POST",
                        "path": self.path,
                        "headers": dict(self.headers),
                        "body": parsed_body,
                    }
                )
                payload = json.dumps(parent.token_response).encode("utf-8")
                self.send_response(parent.token_status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, format: str, *args: object) -> None:
                return

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        host, port = self._httpd.server_address
        self.base_url = f"http://{host}:{port}"
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join(timeout=5)


@pytest.fixture
def ephemeral_app(tmp_path: Path) -> dict[str, Path]:
    private_key = tmp_path / "test-app.pem"
    public_key = tmp_path / "test-app.pub.pem"
    subprocess.run(
        ["openssl", "genrsa", "-out", str(private_key), "2048"],
        check=True,
        capture_output=True,
        timeout=30,
    )
    private_key.chmod(0o600)
    subprocess.run(
        ["openssl", "rsa", "-in", str(private_key), "-pubout", "-out", str(public_key)],
        check=True,
        capture_output=True,
        timeout=15,
    )
    config = tmp_path / "app.json"
    config.write_text(
        json.dumps(
            {
                "client_id": TEST_CLIENT_ID,
                "installation_id": TEST_INSTALLATION_ID,
                "key_file": str(private_key),
                "secret_name": "github-app-key",
            }
        ),
        encoding="utf-8",
    )
    config.chmod(0o600)
    return {"config": config, "private_key": private_key, "public_key": public_key}


@pytest.fixture
def mock_github() -> Any:
    server = _MockGitHubServer()
    try:
        yield server
    finally:
        server.close()


def _run_helper(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(HELPER_PATH), *args],
        capture_output=True,
        text=True,
        check=False,
        timeout=20,
    )


def test_mint_default_read_profile_with_repo_lookup(
    ephemeral_app: dict[str, Path],
    mock_github: _MockGitHubServer,
) -> None:
    result = _run_helper(
        "--config",
        str(ephemeral_app["config"]),
        "--repo",
        "mkobit/dotfiles",
        "--api-base",
        mock_github.base_url,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == f"{TEST_TOKEN}\n"
    assert result.stderr == ""

    assert [req["method"] for req in mock_github.requests] == ["GET", "POST"]
    assert mock_github.requests[0]["path"] == "/repos/mkobit/dotfiles"

    mint_req = mock_github.requests[1]
    assert mint_req["path"] == f"/app/installations/{TEST_INSTALLATION_ID}/access_tokens"
    assert mint_req["body"] == {
        "repository_ids": [TEST_REPO_ID],
        "permissions": {"contents": "read", "checks": "read"},
    }
    assert "administration" not in mint_req["body"]["permissions"]
    assert "workflows" not in mint_req["body"]["permissions"]

    auth_header = mint_req["headers"]["Authorization"]
    assert auth_header.startswith("Bearer ")
    header, payload = _verify_rs256_jwt(auth_header.removeprefix("Bearer "), ephemeral_app["public_key"])
    assert header == {"alg": "RS256", "typ": "JWT"}
    assert payload["iss"] == TEST_CLIENT_ID
    assert 0 < payload["exp"] - payload["iat"] <= 600


def test_mint_author_profile_with_explicit_repo_id(
    ephemeral_app: dict[str, Path],
    mock_github: _MockGitHubServer,
) -> None:
    result = _run_helper(
        "--config",
        str(ephemeral_app["config"]),
        "--repo-id",
        "424242",
        "--profile",
        "author",
        "--api-base",
        mock_github.base_url,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == f"{TEST_TOKEN}\n"
    assert result.stderr == ""

    assert len(mock_github.requests) == 1
    mint_req = mock_github.requests[0]
    assert mint_req["method"] == "POST"
    assert mint_req["body"] == {
        "repository_ids": [424242],
        "permissions": {"contents": "write", "pull_requests": "write", "checks": "read"},
    }
    assert "administration" not in mint_req["body"]["permissions"]
    assert "workflows" not in mint_req["body"]["permissions"]


def test_rejects_missing_repo_and_repo_id(
    ephemeral_app: dict[str, Path],
    mock_github: _MockGitHubServer,
) -> None:
    result = _run_helper(
        "--config",
        str(ephemeral_app["config"]),
        "--api-base",
        mock_github.base_url,
    )

    assert result.returncode != 0
    assert result.stdout == ""
    assert "--repo" in result.stderr
    assert mock_github.requests == []


@pytest.mark.parametrize("bad_mode", [0o644, 0o640, 0o660, 0o400])
def test_rejects_non_0600_key_file(
    ephemeral_app: dict[str, Path],
    mock_github: _MockGitHubServer,
    bad_mode: int,
) -> None:
    ephemeral_app["private_key"].chmod(bad_mode)

    result = _run_helper(
        "--config",
        str(ephemeral_app["config"]),
        "--repo-id",
        "12345",
        "--api-base",
        mock_github.base_url,
    )

    assert result.returncode != 0
    assert result.stdout == ""
    assert "0600" in result.stderr
    assert mock_github.requests == []


def test_rejects_symlink_key_file(
    ephemeral_app: dict[str, Path],
    mock_github: _MockGitHubServer,
    tmp_path: Path,
) -> None:
    link_path = tmp_path / "key-link.pem"
    link_path.symlink_to(ephemeral_app["private_key"])
    config = tmp_path / "symlink-app.json"
    config.write_text(
        json.dumps(
            {
                "client_id": TEST_CLIENT_ID,
                "installation_id": TEST_INSTALLATION_ID,
                "key_file": str(link_path),
            }
        ),
        encoding="utf-8",
    )

    result = _run_helper(
        "--config",
        str(config),
        "--repo-id",
        "12345",
        "--api-base",
        mock_github.base_url,
    )

    assert result.returncode != 0
    assert result.stdout == ""
    assert "symlink" in result.stderr.lower()
    assert mock_github.requests == []


def test_rejects_relative_key_file(
    mock_github: _MockGitHubServer,
    tmp_path: Path,
) -> None:
    config = tmp_path / "rel-app.json"
    config.write_text(
        json.dumps(
            {
                "client_id": TEST_CLIENT_ID,
                "installation_id": TEST_INSTALLATION_ID,
                "key_file": "relative/key.pem",
            }
        ),
        encoding="utf-8",
    )

    result = _run_helper(
        "--config",
        str(config),
        "--repo-id",
        "12345",
        "--api-base",
        mock_github.base_url,
    )

    assert result.returncode != 0
    assert result.stdout == ""
    assert "absolute" in result.stderr.lower()
    assert mock_github.requests == []


def test_rejects_unknown_profile(ephemeral_app: dict[str, Path]) -> None:
    result = _run_helper(
        "--config",
        str(ephemeral_app["config"]),
        "--repo-id",
        "12345",
        "--profile",
        "admin",
    )

    assert result.returncode != 0
    assert result.stdout == ""


def test_upstream_error_does_not_leak_tokens_or_jwt(
    ephemeral_app: dict[str, Path],
    mock_github: _MockGitHubServer,
) -> None:
    mock_github.token_status = 403
    mock_github.token_response = {"message": "Forbidden", "token": "ghs_should_never_leak"}

    result = _run_helper(
        "--config",
        str(ephemeral_app["config"]),
        "--repo-id",
        "12345",
        "--api-base",
        mock_github.base_url,
    )

    assert result.returncode != 0
    assert result.stdout == ""
    assert "403" in result.stderr
    assert "ghs_" not in result.stderr
    assert "eyJ" not in result.stderr
