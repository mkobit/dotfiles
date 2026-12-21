import json
import os
import re
import subprocess
import tomllib
from pathlib import Path

import httpx2
import pytest

from bin_updater.catalog_guard import DATA, validate_annotation, validate_diff, validate_update
from bin_updater.sync import sync

ROOT = Path(__file__).resolve().parents[4]
PATH = f"{DATA}/bin/fzf.toml"
POLICY = '[bin_updates]\nminimum_release_age = "7d"\n'
PIN = """[bin.fzf]
version = "0.75.0"

[bin.fzf.github_releases]
repo = "junegunn/fzf"
tag_format = "v{version}"
filename_format = "fzf-{version}-{target}.tar.gz"
url_format = "{base}/{repo}/releases/download/{tag}/{filename}"
checksum_type = "sha256"

[bin.fzf.github_releases.platforms]
linux_amd64 = "linux_amd64"

[bin.fzf.github_releases.checksums]
linux_amd64 = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
"""
UPDATED = PIN.replace('version = "0.75.0"', 'version = "0.76.0"')
HASH = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
RELEASE_URL = "https://api.github.com/repos/junegunn/fzf/releases/tags/v0.76.0"
ASSET_NAME = "fzf-0.76.0-linux_amd64.tar.gz"
ASSET_URL = f"https://github.com/junegunn/fzf/releases/download/v0.76.0/{ASSET_NAME}"
MANIFEST_URL = "https://github.com/junegunn/fzf/releases/download/v0.76.0/SHA256SUMS"
OLD = "2000-01-01T00:00:00Z"


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


@pytest.fixture
def checkout(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    git("init", "-q")
    git("config", "user.name", "Test")
    git("config", "user.email", "test@example.com")
    git("config", "commit.gpgsign", "false")
    git("config", "core.hooksPath", os.devnull)
    path = Path(PATH)
    path.parent.mkdir(parents=True)
    path.write_text(PIN)
    Path(DATA, "bin-updates.toml").write_text(POLICY)
    git("add", ".")
    git("commit", "-qm", "Trusted catalog")
    return path, git("rev-parse", "HEAD")


@pytest.mark.parametrize(
    "failure",
    [
        None,
        "extra edit",
        "invalid version",
        "parent symlink",
        "leaf symlink",
        "fifo",
        "redirect",
        "recent asset",
        "manifest mismatch",
        "oversize",
        "asset id changed",
    ],
)
def test_sync_version_only_checkout(checkout, failure):
    path, commit = checkout
    candidate = UPDATED
    if failure == "extra edit":
        candidate = UPDATED.replace("junegunn/fzf", "example/wrong")
    if failure == "invalid version":
        candidate = UPDATED.replace("0.76.0", "../0.76.0")
    path.write_text(candidate)
    if failure == "parent symlink":
        path.parent.rename("catalogs")
        path.parent.symlink_to(Path.cwd() / "catalogs", target_is_directory=True)
    if failure == "leaf symlink":
        path.rename("target")
        path.symlink_to(Path.cwd() / "target")
    if failure == "fifo":
        path.unlink()
        os.mkfifo(path)

    calls = []

    def respond(request):
        url = str(request.url)
        calls.append(url)
        assert "authorization" not in request.headers
        if url == RELEASE_URL:
            release_reads = calls.count(RELEASE_URL)
            release = {
                "tag_name": "v0.76.0",
                "draft": False,
                "prerelease": False,
                "published_at": OLD,
                "assets": [
                    {
                        "id": 10,
                        "name": "checksums.txt",
                        "size": 3,
                        "download_count": 0,
                        "browser_download_url": f"{MANIFEST_URL}.other",
                        "updated_at": OLD,
                    },
                    {
                        "id": 11,
                        "name": "SHA256SUMS",
                        "size": 3,
                        "download_count": release_reads - 1,
                        "browser_download_url": MANIFEST_URL,
                        "updated_at": OLD,
                    },
                    {
                        "id": 99 if failure == "asset id changed" and release_reads > 1 else 12,
                        "name": ASSET_NAME,
                        "size": 3,
                        "download_count": release_reads - 1,
                        "browser_download_url": ASSET_URL,
                        "updated_at": "2999-01-01T00:00:00Z" if failure == "recent asset" else OLD,
                    },
                ],
            }
            return httpx2.Response(200, stream=httpx2.ByteStream(json.dumps(release).encode()))
        if url == MANIFEST_URL:
            checksum = "0" * 64 if failure == "manifest mismatch" else HASH.upper()
            return httpx2.Response(200, stream=httpx2.ByteStream(f"{checksum}  {ASSET_NAME}\n".encode()))
        assert url == ASSET_URL
        if failure == "redirect":
            return httpx2.Response(302, headers={"location": "https://github.com.example.org/asset"})
        headers = {"content-length": str(513 * 1024**2)} if failure == "oversize" else {}
        return httpx2.Response(200, headers=headers, stream=httpx2.ByteStream(b"abc"))

    if failure is None:
        stat_result = path.stat()
        os.utime(path, (0, stat_result.st_mtime))

    with httpx2.Client(transport=httpx2.MockTransport(respond)) as client:
        if failure is None:
            sync(PATH, commit, client)
            assert path.read_text() == UPDATED.replace("a" * 64, HASH)
            assert calls == [RELEASE_URL, MANIFEST_URL, ASSET_URL, RELEASE_URL]
        else:
            with pytest.raises((ValueError, OSError)):
                sync(PATH, commit, client)
            if failure == "fifo":
                assert path.is_fifo()
            else:
                assert path.read_text() == candidate
            if failure in {"extra edit", "invalid version", "parent symlink", "leaf symlink", "fifo"}:
                assert calls == []


@pytest.mark.parametrize("failure", [None, "extra platform", "bad digest", "stale", "metadata", "mode"])
def test_catalog_diff(checkout, failure):
    path, base = checkout
    candidate = UPDATED.replace("a" * 64, HASH)
    if failure == "extra platform":
        candidate += f'darwin_amd64 = "{HASH}"\n'
    if failure == "bad digest":
        candidate = candidate.replace(HASH, "deadbeef")
    if failure == "stale":
        candidate = UPDATED
    if failure == "metadata":
        candidate = candidate.replace("junegunn/fzf", "example/wrong")
    if failure == "mode":
        path.chmod(0o755)
    path.write_text(candidate)
    git("add", ".")
    git("commit", "-qm", "Candidate")
    head = git("rev-parse", "HEAD")
    if failure is None:
        validate_diff(base, head)
    else:
        with pytest.raises(ValueError):
            validate_diff(base, head)


@pytest.mark.parametrize("path", sorted((*ROOT.glob(f"{DATA}/bin/*.toml"), *ROOT.glob(f"{DATA}/ai/plugins/*.toml"))))
def test_catalog_annotations_match_metadata(path):
    validate_annotation(path.relative_to(ROOT).as_posix(), path.read_text())


def test_plugin_sync_preserves_review_comments(checkout):
    _, _ = checkout
    path = Path(DATA, "ai/plugins/egm.toml")
    path.parent.mkdir(parents=True)
    old = """[ai.plugins.egm]
version = "0.2.0"
repo = "google/elephant-goldfish-model"
# Reviewed at v0.2.0.
ref = "1111111111111111111111111111111111111111"
sha256 = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
"""
    path.write_text(old)
    git("add", ".")
    git("commit", "-qm", "Trusted plugin pin")
    base = git("rev-parse", "HEAD")
    candidate = old.replace('version = "0.2.0"', 'version = "0.3.0"')
    path.write_text(candidate)
    api = "https://api.github.com/repos/google/elephant-goldfish-model"
    ref = "2" * 40
    archive = f"https://codeload.github.com/google/elephant-goldfish-model/tar.gz/{ref}"
    responses = {
        f"{api}/releases/tags/v0.3.0": {
            "tag_name": "v0.3.0",
            "draft": False,
            "prerelease": False,
            "published_at": OLD,
        },
        f"{api}/git/ref/tags/v0.3.0": {"object": {"sha": ref, "type": "commit"}},
        f"{api}/commits/{ref}": {"sha": ref, "commit": {"committer": {"date": OLD}}},
    }

    def respond(request):
        url = str(request.url)
        body = b"abc" if url == archive else json.dumps(responses[url]).encode()
        return httpx2.Response(200, stream=httpx2.ByteStream(body))

    with httpx2.Client(transport=httpx2.MockTransport(respond)) as client:
        sync(path.as_posix(), base, client)
    assert path.read_text() == candidate.replace("1" * 40, ref).replace("a" * 64, HASH)
    path.write_text(path.read_text().replace("# Reviewed at v0.2.0.", "# Reviewed at v0.3.0."))
    git("add", ".")
    git("commit", "-qm", "Retagged review")
    with pytest.raises(ValueError, match="Unexpected source edits"):
        validate_diff(base, git("rev-parse", "HEAD"))


def test_multiversion_catalog_fails_closed(checkout):
    path, _ = checkout
    before = PIN + '\n[bin.fzf.another]\nversion = "1.0.0"\n'
    path.write_text(before)
    git("add", ".")
    git("commit", "-qm", "Multiple versions")
    baseline = git("rev-parse", "HEAD")
    path.write_text(before.replace("0.75.0", "0.76.0"))
    transport = httpx2.MockTransport(lambda _: pytest.fail("Unexpected download"))
    with httpx2.Client(transport=transport) as client, pytest.raises(ValueError, match="Expected one managed version"):
        sync(PATH, baseline, client)


def test_claude_redirect_uses_no_credentials_and_checks_asset_age(checkout):
    path = Path(DATA, "bin/claude.toml")
    old = """[bin.claude]
version = "2.1.346"
[bin.claude.updater]
source = "claude"
repo = "anthropics/claude-code"
manifest_url_format = "https://downloads.claude.ai/claude-code-releases/{version}/manifest.json"
[bin.claude.direct_release]
checksum_type = "sha256"
url_format = "https://downloads.claude.ai/claude-code-releases/{version}/{target}/claude"
[bin.claude.direct_release.platforms]
darwin_arm64 = "darwin-arm64"
[bin.claude.direct_release.checksums]
darwin_arm64 = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
"""
    path.write_text(old)
    git("add", ".")
    git("commit", "-qm", "Trusted Claude catalog")
    baseline = git("rev-parse", "HEAD")
    revised = old.replace('version = "2.1.346"', 'version = "2.1.347"')
    assert revised != old
    path.write_text(revised)
    api = "https://api.github.com/repos/anthropics/claude-code/releases/tags/v2.1.347"
    vendor = "https://downloads.claude.ai/claude-code-releases/2.1.347"
    contacted = []

    def respond(request):
        url = str(request.url)
        contacted.append(url)
        assert "authorization" not in request.headers
        assert "cookie" not in request.headers
        if url == api:
            return httpx2.Response(
                200,
                stream=httpx2.ByteStream(
                    json.dumps(
                        {
                            "tag_name": "v2.1.347",
                            "draft": False,
                            "prerelease": False,
                            "published_at": OLD,
                        }
                    ).encode()
                ),
            )
        if url == f"{vendor}/manifest.json":
            body = {"version": "2.1.347", "platforms": {"darwin-arm64": {"binary": "claude", "checksum": HASH}}}
            return httpx2.Response(200, stream=httpx2.ByteStream(json.dumps(body).encode()))
        if url == f"{vendor}/darwin-arm64/claude":
            return httpx2.Response(302, headers={"location": f"{vendor}/asset"})
        assert url == f"{vendor}/asset"
        return httpx2.Response(
            200, headers={"last-modified": "Tue, 01 Jan 2999 00:00:00 GMT"}, stream=httpx2.ByteStream(b"abc")
        )

    with (
        httpx2.Client(
            transport=httpx2.MockTransport(respond),
            auth=("github-user", "github-token"),
            cookies={"session": "github-cookie"},
        ) as client,
        pytest.raises(ValueError, match="has not cleared the cooldown"),
    ):
        sync(path.as_posix(), baseline, client)
    assert contacted[-1] == f"{vendor}/asset"
    assert path.read_text() == revised


def test_manual_chafa_update_uses_trusted_checksum_platforms(checkout):
    path = Path(DATA, "bin/chafa.toml")
    content = (ROOT / path).read_text()
    path.write_text(content)
    git("add", ".")
    git("commit", "-qm", "Trusted Chafa catalog")
    baseline = git("rev-parse", "HEAD")
    trusted = tomllib.loads(content)["bin"]["chafa"]
    version = trusted["version"]
    checksum = trusted["direct_release"]["checksums"]["linux_amd64"]
    candidate = content.replace(f'version = "{version}"', 'version = "999.0.0"').replace(checksum, HASH)
    path.write_text(candidate)
    git("add", ".")
    git("commit", "-qm", "Manual Chafa update")
    validate_diff(baseline, git("rev-parse", "HEAD"))
    path.write_text(candidate.replace(HASH, checksum))
    transport = httpx2.MockTransport(lambda _: pytest.fail("Unexpected download"))
    with httpx2.Client(transport=transport) as client, pytest.raises(ValueError, match="no supported GitHub"):
        sync(path.as_posix(), baseline, client)


@pytest.mark.parametrize(
    "after,version_only",
    [
        (UPDATED.replace(f'linux_amd64 = "{"a" * 64}"', ""), False),
        (UPDATED.replace("0.76.0", "0.76.0-rc1").replace("a" * 64, HASH), False),
        (UPDATED.replace("a" * 64, HASH), True),
    ],
)
def test_validate_update_rejects_invalid_candidate(after, version_only):
    with pytest.raises(ValueError):
        validate_update(PATH, PIN, after, version_only=version_only)


@pytest.mark.parametrize("kind", ["missing", "duplicate", "wrong depName", "permissive extractVersion"])
def test_validate_annotation_rejects_invalid_fzf_annotation(kind):
    content = (ROOT / PATH).read_text()
    annotation = next(line for line in content.splitlines() if line.startswith("# renovate:"))
    if kind == "missing":
        content = content.replace(annotation + "\n", "")
    elif kind == "duplicate":
        content = content.replace(annotation + "\n", annotation + "\n" + annotation + "\n")
    elif kind == "wrong depName":
        content = content.replace("depName=junegunn/fzf", "depName=example/fzf")
    else:
        content = content.replace("[0-9]{1,9}\\.[0-9]{1,9}\\.[0-9]{1,9}", ".*")
    with pytest.raises(ValueError):
        validate_annotation(PATH, content)


def test_runtime_annotations_match_upstream_tags():
    content = (ROOT / DATA / "mise_global_tools.toml").read_text()
    tools = tomllib.loads(content)["mise"]["global_tools"]
    expected = {
        "python": ("python-version", "python", "3.14.10", "3.14.10"),
        "java": ("github-releases", "adoptium/temurin21-binaries", "jdk-21.0.13+9", "21.0.13+9"),
        "bun": ("github-releases", "oven-sh/bun", "bun-v1.4.5", "1.4.5"),
        "node": ("node-version", "node", "22.23.5", "22.23.5"),
        "uv": ("github-releases", "astral-sh/uv", "0.12.10", "0.12.10"),
        "ollama": ("github-releases", "ollama/ollama", "v0.40.19", "0.40.19"),
    }
    assert set(tools) == set(expected)
    assert content.count("# renovate:") == len(expected)
    for tool, (datasource, repo, tag, version) in expected.items():
        annotation, pin = content.split(f"[mise.global_tools.{tool}]\n", 1)[1].splitlines()[:2]
        prefix = f"# renovate: datasource={datasource} depName={repo} extractVersion="
        assert annotation.strip().startswith(prefix)
        assert pin.strip() == f'version = "{tools[tool]["version"]}"'
        pattern = annotation.strip().removeprefix(prefix).replace("(?<version>", "(?P<version>")
        match = re.fullmatch(pattern, tag)
        assert match and match["version"] == version
