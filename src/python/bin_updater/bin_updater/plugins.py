"""Update commit-pinned AI plugin sources in the chezmoi data directory."""

import json
import tomllib
from collections.abc import Mapping, Sequence
from functools import reduce
from pathlib import Path
from typing import Any

import tomlkit

from bin_updater.catalog import ToolCatalog
from bin_updater.catalog_guard import COMMIT
from bin_updater.client import ReleaseClient, TextFetcher
from bin_updater.policy import configured_age
from bin_updater.pr_summary import update_title
from bin_updater.service import (
    ToolUpdateResult,
    _release_notes,
    select_update,
    unchanged_result,
)

NAME_PREFIX = "ai-plugin-"
DEFAULT_PLUGIN_DIR = Path("src/chezmoi/.chezmoidata/ai/plugins")
MAX_TAG_DEPTH = 3


class PluginPin(ToolCatalog):
    ref: str
    sha256: str
    key: str


def archive_url(repo: str, ref: str) -> str:
    """Return the archive that chezmoi downloads for a plugin pin."""
    return f"https://codeload.github.com/{repo}/tar.gz/{ref}"


def retag_comments(content: str, old_version: str, new_version: str) -> str:
    """Move the version in review and release comments, leaving other lines unchanged."""
    swaps = (
        (f"reviewed at v{old_version}", f"reviewed at v{new_version}"),
        (f"/releases/tag/v{old_version}", f"/releases/tag/v{new_version}"),
    )

    def retag(line: str) -> str:
        if not line.lstrip().startswith("#"):
            return line
        return reduce(lambda text, swap: text.replace(*swap), swaps, line)

    return "".join(retag(line) for line in content.splitlines(keepends=True))


def load_plugin_pins(directory: Path, policy: Mapping[str, Any]) -> Sequence[PluginPin]:
    """Load updatable plugin pins; skip retired plugins and plugins without a version or GitHub repo."""
    pins: list[PluginPin] = []
    for path in sorted(directory.glob("*.toml")):
        plugins = tomllib.loads(path.read_text(encoding="utf-8")).get("ai", {}).get("plugins", {})
        for key, data in plugins.items():
            if data.get("retired") or not all(isinstance(data.get(field), str) for field in ("version", "repo", "ref")):
                continue
            name = f"{NAME_PREFIX}{key}"
            pins.append(
                PluginPin(
                    name=name,
                    key=key,
                    path=path,
                    version=data["version"],
                    repo=data["repo"],
                    ref=data["ref"],
                    sha256=str(data.get("sha256", "")),
                    minimum_release_age=configured_age(policy, name),
                    platforms={},
                    filename_format="",
                )
            )
    return pins


def resolve_tag_commit(client: TextFetcher, repo: str, tag: str) -> str:
    """Resolve a tag to its commit, dereferencing annotated tags."""
    obj = json.loads(client.fetch_text(f"https://api.github.com/repos/{repo}/git/ref/tags/{tag}"))["object"]
    for _ in range(MAX_TAG_DEPTH):
        sha = obj["sha"]
        if not isinstance(sha, str) or not COMMIT.fullmatch(sha):
            raise ValueError("Expected a full Git object ID")
        if obj["type"] == "commit":
            return sha
        if obj["type"] != "tag":
            break
        obj = json.loads(client.fetch_text(f"https://api.github.com/repos/{repo}/git/tags/{sha}"))["object"]
    raise ValueError(f"Tag {tag} in {repo} does not resolve to a commit")


def update_pin_content(content: str, pin: PluginPin, version: str, ref: str, sha256: str) -> str:
    doc = tomlkit.parse(content)
    table = doc["ai"]["plugins"][pin.key]
    table["version"] = version
    table["ref"] = ref
    table["sha256"] = sha256
    return tomlkit.dumps(doc)


def update_plugin(pin: PluginPin, client: ReleaseClient, dry_run: bool = False) -> ToolUpdateResult:
    """Update one plugin pin if a newer mature stable release exists."""
    selected = select_update(pin, client)
    if selected is None:
        return unchanged_result(pin)
    releases, release, version, cooldown = selected
    tag = pin.tag_format.replace("{version}", version)
    ref = resolve_tag_commit(client, pin.repo, tag)
    sha256 = client.compute_asset_hash(archive_url(pin.repo, ref))
    if not dry_run:
        content = pin.path.read_text(encoding="utf-8")
        pin.path.write_text(update_pin_content(content, pin, version, ref, sha256), encoding="utf-8")
    notes = _release_notes(pin, releases, version, str(release["published_at"]), cooldown)
    return ToolUpdateResult(
        tool_name=pin.name,
        changed=True,
        old_version=pin.version,
        new_version=version,
        pr_title=update_title(pin.name, pin.version, version),
        pr_body=f"{notes}\nPinned commit `{ref}`, archive SHA-256 `{sha256}`.\n",
    )
