import json
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from bin_updater import main as main_module
from bin_updater.main import app
from bin_updater.plugins import load_plugin_pins, update_plugin

POLICY = {"minimum_release_age": "7d", "tools": {}}
OLD_REF = "a" * 40
NEW_REF = "b" * 40
TAG_OBJECT = "c" * 40
OLD_SHA = "1" * 64
NEW_SHA = "2" * 64
PIN = f"""[ai.plugins.demo]
version = "1.0.0"
repo = "example/demo"
# Skills reviewed at v1.0.0.
# https://github.com/example/demo/releases/tag/v1.0.0
ref = "{OLD_REF}"
sha256 = "{OLD_SHA}"
host = "github"

[ai.authored_plugins.dotfiles.demo]
description = "Reviewed at v1.0.0 stays in non-comment text."
"""
OTHER = "[ai.plugins.other]\npolicy = 'remove'\n"
UNVERSIONED = '[ai.plugins.nover]\nrepo = "example/nover"\n'


class FakeClient:
    def __init__(self, releases: Sequence[Mapping[str, Any]], *, annotated: bool = False) -> None:
        self.releases = releases
        self.annotated = annotated
        self.downloads: list[str] = []

    def list_releases(
        self, repo: str, *, stop_when: Callable[[Mapping[str, Any]], bool] | None = None
    ) -> Sequence[Mapping[str, Any]]:
        return self.releases

    def fetch_text(self, url: str) -> str:
        prefix = "https://api.github.com/repos/example/demo/git/"
        if url.startswith(f"{prefix}ref/tags/"):
            kind, sha = ("tag", TAG_OBJECT) if self.annotated else ("commit", NEW_REF)
            return json.dumps({"object": {"type": kind, "sha": sha}})
        if url == f"{prefix}tags/{TAG_OBJECT}":
            return json.dumps({"object": {"type": "commit", "sha": NEW_REF}})
        raise AssertionError(url)

    def compute_asset_hash(self, url: str) -> str:
        self.downloads.append(url)
        return NEW_SHA


def release(tag: str, *, prerelease: bool = False, published_at: str = "2020-01-01T00:00:00Z") -> dict[str, Any]:
    return {"tag_name": tag, "prerelease": prerelease, "published_at": published_at, "body": f"Notes for {tag}"}


@pytest.fixture
def plugin_dir(tmp_path: Path) -> Path:
    directory = tmp_path / "plugins"
    directory.mkdir()
    (directory / "demo.toml").write_text(PIN, encoding="utf-8")
    (directory / "other.toml").write_text(OTHER, encoding="utf-8")
    (directory / "nover.toml").write_text(UNVERSIONED, encoding="utf-8")
    return directory


def test_load_skips_retired_and_unversioned(plugin_dir: Path) -> None:
    pins = load_plugin_pins(plugin_dir, POLICY)
    assert [pin.name for pin in pins] == ["ai-plugin-demo"]
    assert pins[0].minimum_release_age == "7d"


def test_load_uses_the_tag_format_of_the_plugin(plugin_dir: Path) -> None:
    text = PIN.replace('host = "github"', 'host = "github"\ntag_format = "{version}"')
    (plugin_dir / "demo.toml").write_text(text, encoding="utf-8")
    (pin,) = load_plugin_pins(plugin_dir, POLICY)
    assert pin.tag_format == "{version}"


def test_current_release_is_unchanged(plugin_dir: Path) -> None:
    pin = load_plugin_pins(plugin_dir, POLICY)[0]
    client = FakeClient([release("v1.0.0")])
    assert update_plugin(pin, client).changed is False
    assert client.downloads == []
    assert (plugin_dir / "demo.toml").read_text(encoding="utf-8") == PIN


@pytest.mark.parametrize("annotated", [False, True])
def test_new_release_rewrites_pin_and_preserves_comments(plugin_dir: Path, annotated: bool) -> None:
    pin = load_plugin_pins(plugin_dir, POLICY)[0]
    client = FakeClient([release("v1.1.0"), release("v1.0.0")], annotated=annotated)
    result = update_plugin(pin, client)
    assert (result.changed, result.old_version, result.new_version) == (True, "1.0.0", "1.1.0")
    assert client.downloads == [f"https://codeload.github.com/example/demo/tar.gz/{NEW_REF}"]
    updated = (plugin_dir / "demo.toml").read_text(encoding="utf-8")
    assert updated == (
        PIN.replace('version = "1.0.0"', 'version = "1.1.0"').replace(OLD_REF, NEW_REF).replace(OLD_SHA, NEW_SHA)
    )
    assert "releases/tag/v1.0.0" in updated
    assert "Reviewed at v1.0.0 stays in non-comment text." in updated
    assert "https://github.com/example/demo/releases/tag/v1.1.0" in result.pr_body
    assert NEW_REF in result.pr_body


def test_dry_run_does_not_write(plugin_dir: Path) -> None:
    pin = load_plugin_pins(plugin_dir, POLICY)[0]
    assert update_plugin(pin, FakeClient([release("v1.1.0")]), dry_run=True).changed is True
    assert (plugin_dir / "demo.toml").read_text(encoding="utf-8") == PIN


@pytest.mark.parametrize(
    "candidate",
    [
        release("v1.1.0", prerelease=True),
        release("v1.1.0-rc.1"),
        release("v1.1.0", published_at="2999-01-01T00:00:00Z"),
        release("release-1.1.0"),
    ],
)
def test_ineligible_releases_are_ignored(plugin_dir: Path, candidate: dict[str, Any]) -> None:
    pin = load_plugin_pins(plugin_dir, POLICY)[0]
    assert update_plugin(pin, FakeClient([candidate, release("v1.0.0")])).changed is False


def test_cli_updates_one_plugin(plugin_dir: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(main_module, "load_policy", lambda _source: POLICY)
    monkeypatch.setattr(main_module, "HttpxReleaseClient", lambda token=None: _Context(FakeClient([release("v1.1.0")])))
    handoff = tmp_path / "handoff"
    result = CliRunner().invoke(
        app, ["--tool", "ai-plugin-demo", "--plugin-dir", str(plugin_dir), "--handoff-dir", str(handoff)]
    )
    assert result.exit_code == 0, result.output
    assert (handoff / "ai-plugin-demo.toml").read_text(encoding="utf-8") == (plugin_dir / "demo.toml").read_text(
        encoding="utf-8"
    )
    report = json.loads((handoff / "ai-plugin-demo.json").read_text(encoding="utf-8"))
    assert report[0]["tool_name"] == "ai-plugin-demo"


def test_cli_skips_retired_plugin(plugin_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main_module, "load_policy", lambda _source: POLICY)
    result = CliRunner().invoke(app, ["--tool", "ai-plugin-other", "--plugin-dir", str(plugin_dir)])
    assert result.exit_code == 0
    assert "Skipping" in result.output


class _Context:
    def __init__(self, client: FakeClient) -> None:
        self.client = client

    def __enter__(self) -> FakeClient:
        return self.client

    def __exit__(self, *args: object) -> None:
        return None
