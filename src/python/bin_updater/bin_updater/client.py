import asyncio
import hashlib
from collections.abc import Callable, Mapping, Sequence
from contextlib import AsyncExitStack
from typing import Any, Protocol, Self

import httpx2
from tenacity import AsyncRetrying, Retrying, retry_if_exception, stop_after_attempt, wait_exponential

USER_AGENT = "dotfiles-bin-updater/1.0"
DEFAULT_MAX_PAGES = 20
DEFAULT_PAGE_DELAY_SECONDS = 1.0
DEFAULT_MAX_RETRIES = 3
DEFAULT_RETRY_BACKOFF_SECONDS = 1.0
TRANSIENT_STATUS_CODES = frozenset({429, 502, 503, 504})


def _is_transient_error(exc: BaseException) -> bool:
    if isinstance(exc, httpx2.TransportError):
        return True
    return isinstance(exc, httpx2.HTTPStatusError) and exc.response.status_code in TRANSIENT_STATUS_CODES


class TextFetcher(Protocol):
    def fetch_text(self, url: str) -> str: ...


class ReleaseClient(TextFetcher, Protocol):
    def list_releases(
        self,
        repo: str,
        *,
        stop_when: Callable[[Mapping[str, Any]], bool] | None = None,
    ) -> Sequence[Mapping[str, Any]]: ...

    def compute_asset_hash(self, url: str) -> str: ...


class HttpxReleaseClient:
    def __init__(
        self,
        token: str | None = None,
        client: httpx2.Client | None = None,
        *,
        page_delay: float = DEFAULT_PAGE_DELAY_SECONDS,
        max_retries: int = DEFAULT_MAX_RETRIES,
        retry_backoff: float = DEFAULT_RETRY_BACKOFF_SECONDS,
    ) -> None:
        headers = {
            "User-Agent": USER_AGENT,
            "Accept": "application/vnd.github.v3+json",
        }
        if token is not None:
            headers["Authorization"] = f"Bearer {token}"
        self._headers = headers
        self._page_delay = page_delay
        self._max_retries = max_retries
        self._retry_backoff = retry_backoff
        if client is not None:
            self._client = client
            self._owns_client = False
        else:
            self._client = httpx2.Client(timeout=30.0)
            self._owns_client = True

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    @staticmethod
    def _check_response(resp: httpx2.Response, target: str) -> None:
        if resp.status_code == 403:
            raise RuntimeError(f"GitHub rate limit exceeded or access forbidden for {target}: {resp.text}")
        resp.raise_for_status()

    async def _get_page(
        self,
        async_client: httpx2.AsyncClient | None,
        url: str,
    ) -> httpx2.Response:
        if async_client is not None:
            return await async_client.get(url, headers=self._headers, follow_redirects=True)
        return await asyncio.to_thread(self._client.get, url, headers=self._headers, follow_redirects=True)

    async def _fetch_release_page(
        self,
        semaphore: asyncio.Semaphore,
        async_client: httpx2.AsyncClient | None,
        url: str,
        repo: str,
    ) -> Sequence[Mapping[str, Any]]:
        async for attempt in AsyncRetrying(
            stop=stop_after_attempt(self._max_retries + 1),
            wait=wait_exponential(multiplier=self._retry_backoff),
            retry=retry_if_exception(_is_transient_error),
            reraise=True,
            sleep=asyncio.sleep,
        ):
            with attempt:
                async with semaphore:
                    resp = await self._get_page(async_client, url)
                self._check_response(resp, repo)
                data = resp.json()
                if not isinstance(data, list):
                    raise ValueError(f"Expected list of releases for {repo}, got {type(data).__name__}")
                return data
        raise AssertionError("Unreachable retry loop exit")

    async def _alist_releases(
        self,
        repo: str,
        *,
        stop_when: Callable[[Mapping[str, Any]], bool] | None = None,
        max_pages: int = DEFAULT_MAX_PAGES,
    ) -> Sequence[Mapping[str, Any]]:
        per_page = 30
        releases: list[Mapping[str, Any]] = []
        semaphore = asyncio.Semaphore(1)
        async with AsyncExitStack() as stack:
            async_client = (
                await stack.enter_async_context(httpx2.AsyncClient(timeout=30.0)) if self._owns_client else None
            )
            for page in range(1, max_pages + 1):
                if page > 1 and self._page_delay > 0:
                    await asyncio.sleep(self._page_delay)
                url = f"https://api.github.com/repos/{repo}/releases?per_page={per_page}&page={page}"
                data = await self._fetch_release_page(semaphore, async_client, url, repo)
                releases.extend(data)
                if len(data) < per_page:
                    break
                if stop_when is not None and any(stop_when(release) for release in data):
                    break
        return releases

    def list_releases(
        self,
        repo: str,
        *,
        stop_when: Callable[[Mapping[str, Any]], bool] | None = None,
        max_pages: int = DEFAULT_MAX_PAGES,
    ) -> Sequence[Mapping[str, Any]]:
        return asyncio.run(self._alist_releases(repo, stop_when=stop_when, max_pages=max_pages))

    def _download_headers(self, url: str) -> Mapping[str, str]:
        parsed = httpx2.URL(url)
        if parsed.host in {"github.com", "api.github.com"} and parsed.scheme == "https":
            return self._headers
        return {"User-Agent": USER_AGENT}

    def _sync_retrying(self) -> Retrying:
        return Retrying(
            stop=stop_after_attempt(self._max_retries + 1),
            wait=wait_exponential(multiplier=self._retry_backoff),
            retry=retry_if_exception(_is_transient_error),
            reraise=True,
            sleep=lambda delay: asyncio.run(asyncio.sleep(delay)),
        )

    def fetch_text(self, url: str) -> str:
        for attempt in self._sync_retrying():
            with attempt:
                resp = self._client.get(url, headers=self._download_headers(url), follow_redirects=True)
                self._check_response(resp, url)
                return resp.text
        raise AssertionError("Unreachable retry loop exit")

    def compute_asset_hash(self, url: str) -> str:
        for attempt in self._sync_retrying():
            with attempt:
                hasher = hashlib.sha256()
                with self._client.stream(
                    "GET", url, headers=self._download_headers(url), follow_redirects=True, timeout=60.0
                ) as resp:
                    self._check_response(resp, url)
                    for chunk in resp.iter_bytes(chunk_size=65536):
                        hasher.update(chunk)
                return hasher.hexdigest()
        raise AssertionError("Unreachable retry loop exit")
