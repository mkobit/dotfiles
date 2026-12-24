import asyncio
import json
import re
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from typing import Any, NamedTuple
from urllib.parse import quote

from packaging.version import InvalidVersion, Version
from pydantic import BaseModel

from bin_updater.catalog import CompanionRelease, ToolCatalog, update_catalog_content
from bin_updater.checksums import find_checksum_manifest_asset, is_checksum_manifest_name, parse_checksum_manifest
from bin_updater.client import ReleaseClient
from bin_updater.cooldown import parse_cooldown_to_seconds
from bin_updater.pr_summary import quote_markdown, release_notes_details, update_table, update_title
from bin_updater.release import extract_version_from_tag, resolve_release_filename, select_mature_release


class ToolUpdateResult(BaseModel):
    tool_name: str
    changed: bool
    old_version: str
    new_version: str
    error: str | None = None
    pr_title: str = ""
    pr_body: str = ""


def _release_version(release: Mapping[str, Any], tag_format: str) -> Version | None:
    if release.get("draft", False):
        return None
    tag = str(release.get("tag_name", ""))
    version = extract_version_from_tag(tag, tag_format)
    if "{version}" not in tag_format or tag_format.replace("{version}", version) != tag:
        return None
    try:
        parsed = Version(version)
    except InvalidVersion:
        return None
    return parsed


def _stable_version(release: Mapping[str, Any], tag_format: str) -> Version | None:
    parsed = _release_version(release, tag_format)
    if parsed is None or release.get("prerelease", False) or parsed.is_prerelease or parsed.is_devrelease:
        return None
    return parsed


def _release_notes(
    catalog: ToolCatalog,
    releases: Sequence[Mapping[str, Any]],
    target_version: str,
    published_at: str,
    cooldown: int,
) -> str:
    old, new = Version(catalog.version), Version(target_version)
    selected = sorted(
        (
            (version, release)
            for release in releases
            if (version := _release_version(release, catalog.tag_format)) is not None and old < version <= new
        ),
        key=lambda item: item[0],
    )
    repo_url = f"https://github.com/{catalog.repo}"
    old_tag = quote(catalog.tag_format.replace("{version}", catalog.version), safe="")
    new_tag = quote(catalog.tag_format.replace("{version}", target_version), safe="")
    table = update_table(catalog.version, target_version, published_at, cooldown)
    compare = f"[Compare changes]({repo_url}/compare/{old_tag}...{new_tag})"
    release_notes = []
    for _, release in selected:
        tag = str(release["tag_name"])
        url = release.get("html_url") or f"{repo_url}/releases/tag/{quote(tag, safe='')}"
        body = release.get("body")
        if isinstance(body, str) and body.strip():
            release_notes.append(f"Sourced from [{tag}]({url}):\n\n{quote_markdown(body)}")
        else:
            release_notes.append(f"No release notes were provided for [{tag}]({url}).")
    notes = release_notes_details("\n\n".join(release_notes))
    return f"{table}\n\n{compare}\n\n{notes}\n"


def _resolve_platform_checksums(
    catalog: ToolCatalog, target_version: str, release: Mapping[str, Any], client: ReleaseClient
) -> Mapping[str, str]:
    if catalog.source == "claude":
        return _claude_checksums(catalog, target_version, client)
    assets = release.get("assets", ())
    asset_by_name = {str(a.get("name")): a for a in assets if isinstance(a, Mapping)}
    manifest_asset = find_checksum_manifest_asset(assets)
    url = manifest_asset.get("browser_download_url") if manifest_asset is not None else None
    published = parse_checksum_manifest(client.fetch_text(str(url))) if url is not None else {}

    def _hash_for_platform(platform: str) -> str:
        gr = {"platforms": catalog.platforms, "ext": catalog.ext, "filename_format": catalog.filename_format}
        expected = resolve_release_filename(catalog.name, gr, target_version, platform)
        if expected in published:
            return published[expected]
        asset = asset_by_name.get(expected)
        if asset is None or "browser_download_url" not in asset:
            raise ValueError(f"Asset '{expected}' not found for platform '{platform}' in release {target_version}")
        return client.compute_asset_hash(str(asset["browser_download_url"]))

    platforms = list(catalog.platforms)
    if len(platforms) <= 1:
        return {platform: _hash_for_platform(platform) for platform in platforms}
    with ThreadPoolExecutor(max_workers=min(len(platforms), 4)) as executor:
        hashes = list(executor.map(_hash_for_platform, platforms))
    return dict(zip(platforms, hashes, strict=True))


def _published_checksums(assets: Sequence[Mapping[str, Any]], client: ReleaseClient) -> Mapping[str, str]:
    """Merge every checksum manifest of a release. Reject manifests that disagree."""
    published: dict[str, str] = {}
    for asset in assets:
        if not is_checksum_manifest_name(str(asset.get("name", ""))):
            continue
        manifest = client.fetch_text(str(asset["browser_download_url"]))
        for filename, sha in parse_checksum_manifest(manifest).items():
            if published.setdefault(filename, sha.lower()) != sha.lower():
                raise ValueError(f"Release manifests disagree on the checksum for '{filename}'")
    return published


def _resolve_release_set(
    catalog: ToolCatalog, target_version: str, release: Mapping[str, Any], client: ReleaseClient
) -> tuple[Mapping[str, str], Mapping[tuple[str, str], Mapping[str, str]]]:
    """Resolve all downloads of a tool with companions from one release, or fail."""
    for companion in catalog.companions:
        if (companion.repo, companion.tag_format) != (catalog.repo, catalog.tag_format):
            raise ValueError(f"Companion '{companion.name}' must use the same repo and tag format as {catalog.name}")
    assets = release.get("assets", ())
    names = {str(asset.get("name")) for asset in assets}
    published = _published_checksums(assets, client)

    def checksums(download: ToolCatalog | CompanionRelease) -> Mapping[str, str]:
        gr = {"platforms": download.platforms, "ext": download.ext, "filename_format": download.filename_format}
        result: dict[str, str] = {}
        for platform in download.platforms:
            filename = resolve_release_filename(download.name, gr, target_version, platform)
            if filename not in names:
                raise ValueError(f"Asset '{filename}' not found in release {target_version}")
            if filename not in published:
                raise ValueError(f"No published checksum for '{filename}' in release {target_version}")
            result[platform] = published[filename]
        return result

    return checksums(catalog), {(c.group, c.name): checksums(c) for c in catalog.companions}


def _claude_checksums(catalog: ToolCatalog, version: str, client: ReleaseClient) -> Mapping[str, str]:
    manifest = json.loads(client.fetch_text(catalog.manifest_url_format.format(version=version)))
    if not isinstance(manifest, Mapping) or manifest.get("version") != version:
        raise ValueError(f"Claude manifest version does not match {version}")
    platforms = manifest.get("platforms")
    if not isinstance(platforms, Mapping) or not catalog.platforms:
        raise ValueError("Claude manifest requires configured platforms")

    def checksum(target: str) -> str:
        item = platforms.get(target)
        if not isinstance(item, Mapping) or item.get("binary") != "claude":
            raise ValueError(f"Invalid Claude binary for platform {target}")
        value = item.get("checksum")
        if not isinstance(value, str) or re.fullmatch(r"[0-9a-fA-F]{64}", value) is None:
            raise ValueError(f"Invalid Claude checksum for platform {target}")
        return value.lower()

    return {platform: checksum(target) for platform, target in catalog.platforms.items()}


class SelectedRelease(NamedTuple):
    releases: Sequence[Mapping[str, Any]]
    release: Mapping[str, Any]
    version: str
    cooldown: int


def select_update(catalog: ToolCatalog, client: ReleaseClient) -> SelectedRelease | None:
    """Select the newest mature stable release that is newer than the catalog version."""
    cooldown = parse_cooldown_to_seconds(catalog.minimum_release_age)
    current_version = Version(catalog.version)

    def _stop_when(release: Mapping[str, Any]) -> bool:
        stable = _stable_version(release, catalog.tag_format)
        return stable is not None and stable <= current_version

    releases = client.list_releases(catalog.repo, stop_when=_stop_when)
    stable_releases = [r for r in releases if _stable_version(r, catalog.tag_format) is not None]
    release = select_mature_release(stable_releases, cooldown)
    if release is None:
        return None
    target_version = extract_version_from_tag(str(release.get("tag_name", "")), catalog.tag_format)
    if Version(target_version) <= current_version:
        return None
    return SelectedRelease(releases, release, target_version, cooldown)


def unchanged_result(catalog: ToolCatalog) -> ToolUpdateResult:
    return ToolUpdateResult(
        tool_name=catalog.name, changed=False, old_version=catalog.version, new_version=catalog.version
    )


def update_tool(
    catalog: ToolCatalog,
    client: ReleaseClient,
    dry_run: bool = False,
) -> ToolUpdateResult:
    """Update a single tool catalog if a newer mature release is available."""
    selected = select_update(catalog, client)
    if selected is None:
        return unchanged_result(catalog)
    releases, release, target_version, cooldown = selected
    pr_body = _release_notes(catalog, releases, target_version, str(release["published_at"]), cooldown)
    companion_checksums: Mapping[tuple[str, str], Mapping[str, str]] = {}
    if catalog.companions:
        new_checksums, companion_checksums = _resolve_release_set(catalog, target_version, release, client)
    else:
        new_checksums = _resolve_platform_checksums(catalog, target_version, release, client)
    if not dry_run:
        content = catalog.path.read_text(encoding="utf-8")
        updated = update_catalog_content(content, target_version, new_checksums, companion_checksums)
        catalog.path.write_text(updated, encoding="utf-8")
    return ToolUpdateResult(
        tool_name=catalog.name,
        changed=True,
        old_version=catalog.version,
        new_version=target_version,
        pr_title=update_title(catalog.name, catalog.version, target_version),
        pr_body=pr_body,
    )


DEFAULT_TOOL_DELAY_SECONDS = 1.0


def run_updates[C: ToolCatalog](
    catalogs: Sequence[C],
    client: ReleaseClient,
    dry_run: bool = False,
    *,
    tool_delay: float = DEFAULT_TOOL_DELAY_SECONDS,
    update: Callable[[C, ReleaseClient, bool], ToolUpdateResult] | None = None,
) -> Sequence[ToolUpdateResult]:
    """Execute updates across catalogs sequentially with inter-tool pacing."""

    def _safe_update(catalog: C) -> ToolUpdateResult:
        try:
            if update is not None:
                return update(catalog, client, dry_run)
            return update_tool(catalog, client, dry_run=dry_run)
        except Exception as exc:
            return ToolUpdateResult(
                tool_name=catalog.name,
                changed=False,
                old_version=catalog.version,
                new_version=catalog.version,
                error=str(exc),
            )

    results: list[ToolUpdateResult] = []
    for idx, catalog in enumerate(catalogs):
        if idx > 0 and tool_delay > 0:
            asyncio.run(asyncio.sleep(tool_delay))
        results.append(_safe_update(catalog))
    return results
