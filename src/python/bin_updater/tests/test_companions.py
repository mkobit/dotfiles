import hashlib
import json
import tomllib
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, Self

import pytest
from typer.testing import CliRunner

from bin_updater.catalog_guard import DATA, validate_update
from bin_updater.main import app
from bin_updater.publisher import approved_catalog

ROOT = Path(__file__).resolve().parents[4]
PATH = f"{DATA}/bin/openshell.toml"
CATALOG = (ROOT / PATH).read_text(encoding="utf-8")
REPO = "ai-openshell/openshell"
NEW_VERSION = "999.0.0"
OTHER = """[bin.other]
version = "1.0.0"

[bin.other.github_releases]
repo = "example/other"
filename_format = "other-{target}"

[bin.other.github_releases.platforms]
linux_amd64 = "linux"

[bin.other.github_releases.checksums]
linux_amd64 = "old"
"""
CLI_ASSETS = [
    "openshell-aarch64-apple-darwin.tar.gz",
    "openshell-x86_64-unknown-linux-musl.tar.gz",
    "openshell-aarch64-unknown-linux-musl.tar.gz",
]
GATEWAY = "openshell-gateway-x86_64-unknown-linux-gnu.tar.gz"
DRIVER = "openshell-driver-vm-x86_64-unknown-linux-gnu.tar.gz"
# Upstream splits the checksums over more than one manifest.
MANIFESTS = {
    "openshell-checksums-sha256.txt": [*CLI_ASSETS, DRIVER],
    "openshell-gateway-checksums-sha256.txt": [GATEWAY],
}


def sha(name: str) -> str:
    return hashlib.sha256(name.encode()).hexdigest()


class Upstream:
    def __init__(self, *, no_asset: str = "", no_checksum: str = "", bad_checksum: str = "") -> None:
        self.no_asset = no_asset
        self.manifests = {
            manifest: "".join(
                f"{'invalid' if name == bad_checksum else sha(name)}  {name}\n" for name in names if name != no_checksum
            )
            for manifest, names in MANIFESTS.items()
        }

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> None:
        pass

    def list_releases(
        self, repo: str, *, stop_when: Callable[[Mapping[str, Any]], bool] | None = None
    ) -> Sequence[Mapping[str, Any]]:
        if repo != REPO:
            return [{"tag_name": "v1.0.0", "published_at": "2020-01-01T00:00:00Z"}]
        names = [*CLI_ASSETS, GATEWAY, DRIVER, *MANIFESTS]
        assets = [
            {"name": name, "browser_download_url": f"https://example.com/{name}"}
            for name in names
            if name != self.no_asset
        ]
        return [{"tag_name": f"v{NEW_VERSION}", "published_at": "2020-01-01T00:00:00Z", "assets": assets}]

    def fetch_text(self, url: str) -> str:
        return self.manifests[url.removeprefix("https://example.com/")]

    def compute_asset_hash(self, url: str) -> str:
        return sha(url.removeprefix("https://example.com/"))


def run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, upstream: Upstream) -> tuple[int, Path]:
    catalogs = tmp_path / "bin"
    catalogs.mkdir()
    (catalogs / "openshell.toml").write_text(CATALOG, encoding="utf-8")
    (catalogs / "other.toml").write_text(OTHER, encoding="utf-8")
    monkeypatch.setattr("bin_updater.main.load_policy", lambda _source: {"minimum_release_age": "2d"})
    monkeypatch.setattr("bin_updater.main.HttpxReleaseClient", lambda token: upstream)
    handoff = tmp_path / "handoff"
    result = CliRunner().invoke(app, ["--all", "--catalog-dir", str(catalogs), "--handoff-dir", str(handoff)])
    return result.exit_code, tmp_path


def test_updates_all_parts_together_and_passes_both_guards(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    exit_code, root = run(tmp_path, monkeypatch, Upstream())

    assert exit_code == 0
    updated = (root / "bin/openshell.toml").read_text(encoding="utf-8")
    tool = tomllib.loads(updated)["bin"]["openshell"]
    assert tool["version"] == tool["microvm"]["version"] == NEW_VERSION
    assert set(tool["github_releases"]["checksums"].values()) == {sha(name) for name in CLI_ASSETS}
    releases = tool["microvm"]["releases"]
    assert releases["openshell-gateway"]["checksums"] == {"linux_amd64": sha(GATEWAY)}
    assert releases["openshell-driver-vm"]["checksums"] == {"linux_amd64": sha(DRIVER)}
    assert (root / "bin/other.toml").read_text(encoding="utf-8") == OTHER

    assert validate_update(PATH, CATALOG, updated) == NEW_VERSION
    handoff = (root / "handoff/openshell.toml").read_text(encoding="utf-8")
    assert approved_catalog(CATALOG, handoff, "openshell")[0] == updated
    assert json.loads((root / "handoff/openshell.json").read_text())[0]["new_version"] == NEW_VERSION


@pytest.mark.parametrize("part", [CLI_ASSETS[0], GATEWAY, DRIVER])
@pytest.mark.parametrize("failure", ["no_asset", "no_checksum", "bad_checksum"])
def test_incomplete_release_changes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, part: str, failure: str
) -> None:
    exit_code, root = run(tmp_path, monkeypatch, Upstream(**{failure: part}))

    assert exit_code == 1
    assert (root / "bin/openshell.toml").read_text(encoding="utf-8") == CATALOG
    assert not (root / "handoff/openshell.toml").exists()
    assert (root / "handoff/failures.txt").read_text() == "openshell\n"


def full_update() -> str:
    """Edit every permitted value in the real catalog."""
    document = tomllib.loads(CATALOG)["bin"]["openshell"]
    content = CATALOG.replace(f'version = "{document["version"]}"', f'version = "{NEW_VERSION}"')
    downloads = [document["github_releases"], *document["microvm"]["releases"].values()]
    for download in downloads:
        for value in download["checksums"].values():
            content = content.replace(value, sha(value))
    return content


def checksum(release: str) -> str:
    tool = tomllib.loads(CATALOG)["bin"]["openshell"]
    return sha(tool["microvm"]["releases"][release]["checksums"]["linux_amd64"])


VERSION_LINE = f'version = "{NEW_VERSION}"'
GUARD_REJECTS: dict[str, Callable[[str], str]] = {
    "cli version only": lambda s: s.replace(VERSION_LINE, 'version = "998.0.0"', 1),
    "microvm version only": lambda s: 'version = "998.0.0"'.join(s.rsplit(VERSION_LINE, 1)),
    "companion repo": lambda s: 'repo            = "example/fork"'.join(s.rsplit(f'repo            = "{REPO}"', 1)),
    "companion platform": lambda s: s.replace("x86_64-unknown-linux-gnu", "x86_64-evil", 1),
    "companion checksum format": lambda s: s.replace(checksum("openshell-gateway"), "deadbeef"),
    "extra checksum": lambda s: s + f'darwin_arm64 = "{"0" * 64}"\n',
    "extra version": lambda s: s + '\n[bin.openshell.extra]\nversion = "1.0.0"\n',
    "extra companion group": lambda s: s + f"\n[bin.openshell.extra]\n{VERSION_LINE}\nreleases = {{}}\n",
    "removed companion": lambda s: s.split("\n[bin.openshell.microvm.releases.openshell-driver-vm]")[0] + "\n",
}


@pytest.mark.parametrize("edit", GUARD_REJECTS.values(), ids=GUARD_REJECTS.keys())
@pytest.mark.parametrize("guard", ["pull request", "publisher"])
def test_guards_reject_disallowed_edit(guard: str, edit: Callable[[str], str]) -> None:
    candidate = edit(full_update())
    assert candidate != full_update()
    with pytest.raises((ValueError, KeyError)):
        if guard == "publisher":
            approved_catalog(CATALOG, candidate, "openshell")
        else:
            validate_update(PATH, CATALOG, candidate)


def test_comment_edits_never_reach_the_catalog() -> None:
    candidate = full_update().replace("must use the same release", "can use any release")
    assert candidate != full_update()
    with pytest.raises(ValueError, match="Unexpected source edits"):
        validate_update(PATH, CATALOG, candidate)
    # The publisher rebuilds from trusted bytes, so it drops the comment edit.
    assert approved_catalog(CATALOG, candidate, "openshell")[0] == full_update()


def test_guard_rejects_version_only_update() -> None:
    version = tomllib.loads(CATALOG)["bin"]["openshell"]["version"]
    candidate = CATALOG.replace(f'version = "{version}"', VERSION_LINE)
    with pytest.raises(ValueError, match="do not support companion releases"):
        validate_update(PATH, CATALOG, candidate, version_only=True)
