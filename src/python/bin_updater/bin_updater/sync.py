"""Fill a version-only update using a commit supplied by the trusted caller."""

import argparse
import hashlib
import json
import os
import secrets
import stat
import subprocess
import tomllib
from collections.abc import Generator, Iterator
from contextlib import contextmanager, suppress
from datetime import datetime
from email.utils import parsedate_to_datetime
from pathlib import PurePosixPath
from typing import Any
from urllib.parse import quote

import httpx2

from bin_updater.catalog import update_catalog_content
from bin_updater.catalog_guard import CATALOG_PATH, DATA, Catalog, parse_catalog, read_blob, validate_update
from bin_updater.checksums import find_checksum_manifest_asset, parse_checksum_manifest
from bin_updater.client import USER_AGENT
from bin_updater.cooldown import is_release_mature, parse_cooldown_to_seconds
from bin_updater.plugins import archive_url, resolve_tag_commit, update_pin_content
from bin_updater.policy import configured_age
from bin_updater.release import resolve_release_filename

GITHUB_HOSTS = frozenset(
    {
        "api.github.com",
        "github.com",
        "objects.githubusercontent.com",
        "release-assets.githubusercontent.com",
        "codeload.github.com",
    }
)
METADATA_LIMIT = 8 * 1024**2
ASSET_LIMIT = 512 * 1024**2
FILE_LIMIT = 1024**2


def segment(value: str) -> str:
    if not value or value in {".", ".."}:
        raise ValueError("Invalid URL path segment")
    return quote(value, safe="")


def mature(timestamp: str, cooldown: int) -> None:
    if datetime.fromisoformat(timestamp).tzinfo is None or not is_release_mature(timestamp, cooldown):
        raise ValueError(f"Timestamp has not cleared the cooldown: {timestamp}")


class Downloads:
    def __init__(self, client: httpx2.Client, *, claude: bool = False, github_api_token: str | None = None) -> None:
        self.client = client
        self.github_api_token = github_api_token
        self.hosts = GITHUB_HOSTS | {"downloads.claude.ai"} if claude else GITHUB_HOSTS

    @contextmanager
    def stream(
        self, url: str, limit: int, *, github_metadata: bool = False
    ) -> Generator[tuple[httpx2.Response, Iterator[bytes]]]:
        target = httpx2.URL(url)
        for hop in range(6):
            if (
                target.scheme != "https"
                or target.host not in self.hosts
                or target.port not in {None, 443}
                or target.userinfo
            ):
                raise ValueError("Download URL is outside the HTTPS allowlist")
            # Use a fresh request per hop, without session auth, cookies or environment proxies.
            request = httpx2.Request(
                "GET",
                target,
                headers={"Accept-Encoding": "identity", "Cache-Control": "no-cache", "User-Agent": USER_AGENT},
            )
            if hop == 0 and github_metadata and target.host == "api.github.com" and bool(self.github_api_token):
                request.headers["Authorization"] = f"Bearer {self.github_api_token}"
            response = self.client.send(request, stream=True, auth=None, follow_redirects=False)
            try:
                if response.status_code in {301, 302, 303, 307, 308}:
                    target = target.join(response.headers["location"])
                    continue
                response.raise_for_status()
                if response.status_code != 200 or response.headers.get("content-encoding", "identity") != "identity":
                    raise ValueError("Expected a complete, unencoded download")
                if int(response.headers.get("content-length", "0")) > limit:
                    raise ValueError("Download exceeds size limit")
                yield response, bounded_chunks(response, limit)
                return
            finally:
                response.close()
        raise ValueError("Too many download redirects")

    def fetch_text(self, url: str) -> str:
        with self.stream(url, METADATA_LIMIT) as (_, chunks):
            return b"".join(chunks).decode()

    def fetch_github_metadata(self, url: str) -> str:
        with self.stream(url, METADATA_LIMIT, github_metadata=True) as (_, chunks):
            return b"".join(chunks).decode()

    def compute_asset_hash(self, url: str, *, cooldown: int | None = None) -> str:
        with self.stream(url, ASSET_LIMIT) as (response, chunks):
            if cooldown is not None:
                mature(parsedate_to_datetime(response.headers["last-modified"]).isoformat(), cooldown)
            digest = hashlib.sha256()
            for chunk in chunks:
                digest.update(chunk)
            return digest.hexdigest()


class GitHubMetadata:
    def __init__(self, downloads: Downloads) -> None:
        self.downloads = downloads

    def fetch_text(self, url: str) -> str:
        return self.downloads.fetch_github_metadata(url)


def bounded_chunks(response: httpx2.Response, limit: int) -> Iterator[bytes]:
    size = 0
    for chunk in response.iter_raw(chunk_size=65536):
        size += len(chunk)
        if size > limit:
            raise ValueError("Download exceeds size limit")
        yield chunk
    if not size:
        raise ValueError("Empty download")


def release_info(downloads: Downloads, repo: str, tag: str, cooldown: int) -> dict[str, Any]:
    url = f"https://api.github.com/repos/{repo}/releases/tags/{tag}"
    release = json.loads(downloads.fetch_github_metadata(url))
    if release["draft"] is not False or release["prerelease"] is not False or segment(release["tag_name"]) != tag:
        raise ValueError("Expected the exact stable release")
    mature(release["published_at"], cooldown)
    return release


def binary_hashes(
    catalog: Catalog,
    version: str,
    repo: str,
    tag: str,
    cooldown: int,
    downloads: Downloads,
    *,
    unpacked_checksums: bool = False,
) -> dict[str, str]:
    release = release_info(downloads, repo, tag, cooldown)
    configured = catalog.download["platforms"]
    if not configured or catalog.download["checksum_type"] != "sha256":
        raise ValueError("Expected configured platforms with SHA-256 checksums")
    if catalog.name == "claude":
        return claude_hashes(catalog, version, cooldown, downloads)

    assets = release["assets"]
    by_name = {asset["name"]: asset for asset in assets}
    if len(assets) != len(by_name):
        raise ValueError("Duplicate release asset names")
    manifest = by_name.get("SHA256SUMS")
    if manifest is None and not unpacked_checksums:
        manifest = find_checksum_manifest_asset(assets)
    published = {}
    if manifest is not None:
        mature(manifest["updated_at"], cooldown)
        published = parse_checksum_manifest(downloads.fetch_text(manifest["browser_download_url"]))
    hashes = {}
    checked = set()
    if manifest is not None:
        checked.add(manifest["name"])
    for platform in configured:
        filename = resolve_release_filename(catalog.name, catalog.download, version, platform)
        asset = by_name[filename]
        checked.add(filename)
        mature(asset["updated_at"], cooldown)
        url = catalog.download["url_format"].format(
            base="https://github.com", repo=repo, tag=tag, filename=segment(filename)
        )
        if asset["browser_download_url"] != url:
            raise ValueError(f"Release asset URL differs from the catalog URL: {filename}")
        sha = downloads.compute_asset_hash(url)
        if manifest is not None and sha != published.get(filename, "").lower():
            raise ValueError(f"Release manifest checksum mismatch: {filename}")
        digest = asset.get("digest")
        if (digest is not None or unpacked_checksums) and digest != f"sha256:{sha}":
            raise ValueError(f"GitHub asset digest mismatch: {filename}")
        hashes[platform] = sha

    # Ignore counters and other mutable release fields. Recheck only assets used
    # for this update, including the selected checksum manifest.
    def identities(items: list[dict[str, Any]]) -> dict[str, tuple[Any, ...]]:
        selected = [item for item in items if item["name"] in checked]
        if len(selected) != len(checked):
            raise ValueError("Release assets changed during download")
        if len({item["name"] for item in selected}) != len(selected):
            raise ValueError("Duplicate release asset names")
        return {
            item["name"]: tuple(item.get(key) for key in ("id", "browser_download_url", "size", "updated_at", "digest"))
            for item in selected
        }

    if identities(release_info(downloads, repo, tag, cooldown)["assets"]) != identities(assets):
        raise ValueError("Release assets changed during download")
    return hashes


def claude_hashes(catalog: Catalog, version: str, cooldown: int, downloads: Downloads) -> dict[str, str]:
    manifest_url = catalog.metadata["manifest_url_format"].format(version=segment(version))
    manifest = json.loads(downloads.fetch_text(manifest_url))
    if manifest["version"] != version:
        raise ValueError("Claude manifest version mismatch")
    hashes = {}
    for platform, target in catalog.download["platforms"].items():
        asset = manifest["platforms"][target]
        url = catalog.download["url_format"].format(version=segment(version), target=segment(target))
        sha = downloads.compute_asset_hash(url, cooldown=cooldown)
        if asset["binary"] != "claude" or sha != asset["checksum"].lower():
            raise ValueError(f"Claude manifest checksum mismatch: {target}")
        hashes[platform] = sha
    return hashes


@contextmanager
def catalog_directory(path: str) -> Generator[tuple[int, str]]:
    if not CATALOG_PATH.fullmatch(path):
        raise ValueError("Expected a canonical catalog path")
    *parents, name = PurePosixPath(path).parts
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    directory = os.open(".", flags)
    try:
        for part in parents:
            child = os.open(part, flags, dir_fd=directory)
            os.close(directory)
            directory = child
        yield directory, name
    finally:
        os.close(directory)


def read_local(directory: int, name: str) -> tuple[os.stat_result, str]:
    info = os.stat(name, dir_fd=directory, follow_symlinks=False)
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("Expected a regular catalog file")
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    with os.fdopen(fd, "rb") as file:
        opened = os.fstat(file.fileno())
        if not os.path.samestat(info, opened) or not stat.S_ISREG(opened.st_mode):
            raise ValueError("Catalog changed while opening")
        content = file.read(FILE_LIMIT + 1)
    if len(content) > FILE_LIMIT:
        raise ValueError("Catalog exceeds size limit")
    return opened, content.decode()


def write_local(directory: int, name: str, content: str, original: tuple[os.stat_result, str]) -> None:
    temporary = f".bin-updater-{secrets.token_hex(12)}"
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=directory)
    try:
        with os.fdopen(fd, "wb") as file:
            file.write(content.encode())
            os.fchmod(file.fileno(), stat.S_IMODE(original[0].st_mode) & 0o777)
        expected, expected_content = original
        current, current_content = read_local(directory, name)
        # A read can update atime without a change to the catalog.
        if (
            not os.path.samestat(expected, current)
            or expected.st_mode != current.st_mode
            or expected.st_mtime_ns != current.st_mtime_ns
            or expected.st_ctime_ns != current.st_ctime_ns
            or expected_content != current_content
        ):
            raise ValueError("Catalog changed during sync")
        os.replace(temporary, name, src_dir_fd=directory, dst_dir_fd=directory)
    finally:
        with suppress(FileNotFoundError):
            os.unlink(temporary, dir_fd=directory)


def sync(path: str, baseline: str, client: httpx2.Client, *, github_api_token: str | None = None) -> None:
    with catalog_directory(path) as (directory, name):
        original = read_local(directory, name)
        before = read_blob(baseline, path)
        version = validate_update(path, before, original[1], version_only=True)
        catalog = parse_catalog(path, before)
        if "repo" not in catalog.metadata:
            raise ValueError("Catalog has no supported GitHub release source")
        policy = tomllib.loads(read_blob(baseline, f"{DATA}/bin-updates.toml"))["bin_updates"]
        key = f"ai-plugin-{catalog.name}" if catalog.plugin else catalog.name
        cooldown = parse_cooldown_to_seconds(configured_age(policy, key))
        downloads = Downloads(
            client, claude=catalog.name == "claude" and not catalog.plugin, github_api_token=github_api_token
        )
        owner, project = catalog.metadata["repo"].split("/")
        repo = f"{segment(owner)}/{segment(project)}"
        tag = segment(catalog.tag_format.format(version=version))
        if catalog.plugin:
            release_info(downloads, repo, tag, cooldown)
            ref = resolve_tag_commit(GitHubMetadata(downloads), repo, tag)
            commit = json.loads(downloads.fetch_github_metadata(f"https://api.github.com/repos/{repo}/commits/{ref}"))
            if commit["sha"] != ref:
                raise ValueError("Plugin commit mismatch")
            mature(commit["commit"]["committer"]["date"], cooldown)
            sha = downloads.compute_asset_hash(archive_url(repo, ref))
            content = update_pin_content(before, catalog.name, version, ref, sha)
        else:
            hashes = binary_hashes(
                catalog,
                version,
                repo,
                tag,
                cooldown,
                downloads,
                unpacked_checksums=catalog.name in policy.get("unpacked_checksum_tools", []),
            )
            content = update_catalog_content(before, version, hashes)
        validate_update(path, before, content)
        with catalog_directory(path) as (current_directory, _):
            if not os.path.samestat(os.fstat(directory), os.fstat(current_directory)):
                raise ValueError("Catalog directory changed during sync")
        write_local(directory, name, content, original)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--file", required=True)
    args = parser.parse_args()
    try:
        with httpx2.Client(timeout=60, trust_env=False) as client:
            sync(
                args.file,
                os.environ["BIN_UPDATER_TRUSTED_MAIN"],
                client,
                github_api_token=os.environ.get("BIN_UPDATER_DRY_RUN_GITHUB_TOKEN"),
            )
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError, httpx2.HTTPError) as error:
        parser.exit(1, f"bin-updater-sync: {error}\n")


if __name__ == "__main__":
    main()
