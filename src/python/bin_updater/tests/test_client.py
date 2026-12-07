import asyncio
import hashlib
from typing import Any

import httpx2
import pytest

from bin_updater.client import HttpxReleaseClient


def test_list_releases_success() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        assert request.headers["user-agent"] == "dotfiles-bin-updater/1.0"
        assert request.headers["authorization"] == "Bearer test-token"
        assert "repos/owner/repo/releases" in str(request.url)
        return httpx2.Response(200, json=[{"tag_name": "v1.0.0"}])

    mock_client = httpx2.Client(transport=httpx2.MockTransport(handler))
    client = HttpxReleaseClient(token="test-token", client=mock_client)
    releases = client.list_releases("owner/repo")
    assert len(releases) == 1
    assert releases[0]["tag_name"] == "v1.0.0"


def test_list_releases_rate_limit() -> None:
    def handler(_request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(403, text="API rate limit exceeded")

    mock_client = httpx2.Client(transport=httpx2.MockTransport(handler))
    client = HttpxReleaseClient(client=mock_client)
    with pytest.raises(RuntimeError, match="GitHub rate limit exceeded"):
        client.list_releases("owner/repo")


def test_fetch_text() -> None:
    def handler(_request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, text="checksum-manifest-content")

    mock_client = httpx2.Client(transport=httpx2.MockTransport(handler))
    client = HttpxReleaseClient(client=mock_client)
    assert client.fetch_text("https://example.com/manifest") == "checksum-manifest-content"


def test_compute_asset_hash() -> None:
    content = b"sample-binary-payload-data"
    expected_sha = hashlib.sha256(content).hexdigest()

    def handler(_request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, content=content)

    mock_client = httpx2.Client(transport=httpx2.MockTransport(handler))
    client = HttpxReleaseClient(client=mock_client)
    assert client.compute_asset_hash("https://example.com/file.tar.gz") == expected_sha


def test_client_does_not_mutate_caller_headers() -> None:
    mock_client = httpx2.Client(transport=httpx2.MockTransport(lambda _r: httpx2.Response(200, json=[])))
    original_headers = dict(mock_client.headers)
    with HttpxReleaseClient(token="secret", client=mock_client) as client:
        client.list_releases("owner/repo")
    assert dict(mock_client.headers) == original_headers


def test_client_context_manager_closes_owned_client() -> None:
    with HttpxReleaseClient() as client:
        assert not client._client.is_closed
    assert client._client.is_closed


def test_list_releases_reads_all_pages() -> None:
    pages = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        page = int(request.url.params["page"])
        per_page = int(request.url.params["per_page"])
        pages.append(page)
        assert per_page == 30
        return httpx2.Response(200, json=[{"tag_name": f"v{page}.0.0"}] * (per_page if page <= 4 else 1))

    client = HttpxReleaseClient(client=httpx2.Client(transport=httpx2.MockTransport(handler)))
    assert len(client.list_releases("org/app")) == 121
    assert pages == [1, 2, 3, 4, 5]


def test_list_releases_late_api_error() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if int(request.url.params["page"]) == 4:
            return httpx2.Response(500)
        per_page = int(request.url.params["per_page"])
        return httpx2.Response(200, json=[{"tag_name": "v2.0.0"}] * per_page)

    client = HttpxReleaseClient(client=httpx2.Client(transport=httpx2.MockTransport(handler)))
    with pytest.raises(httpx2.HTTPStatusError):
        client.list_releases("org/app")


def test_vendor_manifest_does_not_receive_github_token() -> None:
    seen = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request.url.host)
        if request.url.host == "api.github.com":
            assert request.headers["authorization"] == "Bearer secret"
            return httpx2.Response(200, json=[])
        assert "authorization" not in request.headers
        return httpx2.Response(200, text="manifest")

    with (
        httpx2.Client(transport=httpx2.MockTransport(handler)) as transport,
        HttpxReleaseClient(token="secret", client=transport) as client,
    ):
        client.list_releases("anthropics/claude-code")
        assert client.fetch_text("https://downloads.claude.ai/manifest.json") == "manifest"
    assert seen == ["api.github.com", "downloads.claude.ai"]


def test_owned_client_keeps_github_token_off_vendor_requests(monkeypatch: pytest.MonkeyPatch) -> None:
    original_client = httpx2.Client
    original_async_client = httpx2.AsyncClient
    seen = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request.url.host)
        if request.url.host == "api.github.com":
            assert request.headers["authorization"] == "Bearer secret"
            return httpx2.Response(200, json=[])
        assert "authorization" not in request.headers
        return httpx2.Response(200, text="manifest")

    def client_factory(**kwargs: Any) -> httpx2.Client:
        return original_client(**kwargs, transport=httpx2.MockTransport(handler))

    def async_client_factory(**kwargs: Any) -> httpx2.AsyncClient:
        return original_async_client(**kwargs, transport=httpx2.MockTransport(handler))

    monkeypatch.setattr(httpx2, "Client", client_factory)
    monkeypatch.setattr(httpx2, "AsyncClient", async_client_factory)
    with HttpxReleaseClient(token="secret") as client:
        client.list_releases("anthropics/claude-code")
        assert client.fetch_text("https://downloads.claude.ai/manifest.json") == "manifest"
    assert seen == ["api.github.com", "downloads.claude.ai"]


def test_list_releases_throttles_pages_and_retries_502(monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []
    attempts_for_page_2 = 0

    async def fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    def handler(request: httpx2.Request) -> httpx2.Response:
        nonlocal attempts_for_page_2
        page = int(request.url.params["page"])
        if page == 1:
            return httpx2.Response(200, json=[{"tag_name": f"v1.0.{i}-alpha", "prerelease": True} for i in range(30)])
        attempts_for_page_2 += 1
        if attempts_for_page_2 <= 2:
            return httpx2.Response(502, text="Bad Gateway")
        return httpx2.Response(200, json=[{"tag_name": "v1.0.0", "prerelease": False}])

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    client = HttpxReleaseClient(
        client=httpx2.Client(transport=httpx2.MockTransport(handler)),
        page_delay=0.25,
        max_retries=3,
        retry_backoff=1.0,
    )
    releases = client.list_releases("openai/codex")
    assert len(releases) == 31
    assert attempts_for_page_2 == 3
    assert sleeps == [0.25, 1.0, 2.0]


def test_list_releases_raises_after_exhausting_502_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []

    async def fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    def handler(_request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(502, text="Bad Gateway")

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    client = HttpxReleaseClient(
        client=httpx2.Client(transport=httpx2.MockTransport(handler)),
        max_retries=2,
        retry_backoff=0.5,
    )
    with pytest.raises(httpx2.HTTPStatusError):
        client.list_releases("openai/codex")
    assert sleeps == [0.5, 1.0]


def test_list_releases_stops_early_on_stop_when(monkeypatch: pytest.MonkeyPatch) -> None:
    pages_requested: list[int] = []

    async def fake_sleep(_delay: float) -> None:
        pass

    def handler(request: httpx2.Request) -> httpx2.Response:
        page = int(request.url.params["page"])
        pages_requested.append(page)
        if page == 1:
            return httpx2.Response(200, json=[{"tag_name": f"v2.0.{i}-alpha", "prerelease": True} for i in range(30)])
        if page == 2:
            items = [{"tag_name": f"v1.5.{i}-alpha", "prerelease": True} for i in range(29)]
            items.append({"tag_name": "v1.0.0", "prerelease": False})
            return httpx2.Response(200, json=items)
        return httpx2.Response(200, json=[{"tag_name": "v0.9.0", "prerelease": False}] * 30)

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    client = HttpxReleaseClient(client=httpx2.Client(transport=httpx2.MockTransport(handler)))
    releases = client.list_releases(
        "openai/codex",
        stop_when=lambda r: not r.get("prerelease", False) and r.get("tag_name") == "v1.0.0",
    )
    assert pages_requested == [1, 2]
    assert len(releases) == 60


def test_list_releases_respects_max_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    pages_requested: list[int] = []

    async def fake_sleep(_delay: float) -> None:
        pass

    def handler(request: httpx2.Request) -> httpx2.Response:
        page = int(request.url.params["page"])
        pages_requested.append(page)
        return httpx2.Response(200, json=[{"tag_name": f"v{page}.0.0"}] * 30)

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    client = HttpxReleaseClient(client=httpx2.Client(transport=httpx2.MockTransport(handler)))
    releases = client.list_releases("org/app", max_pages=3)
    assert pages_requested == [1, 2, 3]
    assert len(releases) == 90


def test_fetch_text_retries_transient_502(monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []
    attempts = 0

    async def fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    def handler(_request: httpx2.Request) -> httpx2.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx2.Response(502, text="Bad Gateway")
        return httpx2.Response(200, text="ok-manifest")

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    client = HttpxReleaseClient(
        client=httpx2.Client(transport=httpx2.MockTransport(handler)),
        max_retries=2,
        retry_backoff=0.5,
    )
    assert client.fetch_text("https://example.com/manifest.txt") == "ok-manifest"
    assert attempts == 2
    assert sleeps == [0.5]


def test_compute_asset_hash_retries_transient_502(monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []
    attempts = 0
    payload = b"binary-content"
    expected = hashlib.sha256(payload).hexdigest()

    async def fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    def handler(_request: httpx2.Request) -> httpx2.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx2.Response(502, text="Bad Gateway")
        return httpx2.Response(200, content=payload)

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    client = HttpxReleaseClient(
        client=httpx2.Client(transport=httpx2.MockTransport(handler)),
        max_retries=2,
        retry_backoff=0.5,
    )
    assert client.compute_asset_hash("https://example.com/tool.tar.gz") == expected
    assert attempts == 2
    assert sleeps == [0.5]
