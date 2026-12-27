import base64
import json
import os
import re
import subprocess
import sys
import tomllib
from fnmatch import fnmatch
from pathlib import Path
from typing import Any

import httpx2
import pytest

from bin_updater import renovate_publish
from bin_updater.catalog_guard import DATA, KIT_CATALOGS, KITS, validate_annotation, validate_diff, validate_update
from bin_updater.policy import configured_age
from bin_updater.renovate_generate import changed_catalogs, fill_catalog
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
MANIFEST_URL = "https://api.github.com/repos/junegunn/fzf/releases/assets/11"
OLD = "2000-01-01T00:00:00Z"


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


def commit(message):
    git("add", ".")
    git("commit", "-qm", message)
    return git("rev-parse", "HEAD")


def release(tag, assets=()):
    return {"tag_name": tag, "draft": False, "prerelease": False, "published_at": OLD, "assets": assets}


def json_response(data):
    return httpx2.Response(200, stream=httpx2.ByteStream(json.dumps(data).encode()))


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
    return path, commit("Trusted catalog")


@pytest.mark.parametrize("failure", ["extra edit", "invalid version", "parent symlink", "leaf symlink", "fifo"])
def test_unsafe_input_fails_before_download(checkout, failure):
    path, baseline = checkout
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

    transport = httpx2.MockTransport(lambda _: pytest.fail("Unexpected download"))
    with httpx2.Client(transport=transport) as client, pytest.raises((ValueError, OSError)):
        sync(PATH, baseline, client)
    if failure == "fifo":
        assert path.is_fifo()
    else:
        assert path.read_text() == candidate


@pytest.mark.parametrize(
    "failure",
    [None, "redirect", "recent asset", "manifest mismatch", "manifest omits asset", "oversize", "asset id changed"],
)
def test_sync_version_only_checkout(checkout, failure):
    path, baseline = checkout
    path.write_text(UPDATED)
    calls = []

    def respond(request):
        url = str(request.url)
        calls.append(url)
        assert request.headers.get("authorization") == ("Bearer test-token" if url == RELEASE_URL else None)
        if url == RELEASE_URL:
            release_reads = calls.count(RELEASE_URL)

            def asset(asset_id, name, url):
                return {
                    "id": asset_id,
                    "name": name,
                    "size": 3,
                    "download_count": release_reads - 1,
                    "browser_download_url": url,
                    "updated_at": OLD,
                }

            binary = asset(12, ASSET_NAME, ASSET_URL)
            if failure == "asset id changed" and release_reads > 1:
                binary["id"] = 99
            if failure == "recent asset":
                binary["updated_at"] = "2999-01-01T00:00:00Z"
            assets = [
                asset(10, "checksums.txt", f"{MANIFEST_URL}.other"),
                asset(11, "SHA256SUMS", MANIFEST_URL),
                binary,
            ]
            return json_response(release("v0.76.0", assets))
        if url == MANIFEST_URL:
            checksum = "0" * 64 if failure == "manifest mismatch" else HASH.upper()
            name = "checksums.txt" if failure == "manifest omits asset" else ASSET_NAME
            return httpx2.Response(200, stream=httpx2.ByteStream(f"{checksum}  {name}\n".encode()))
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
            sync(PATH, baseline, client, github_api_token="test-token")
            assert path.read_text() == UPDATED.replace("a" * 64, HASH)
            assert calls == [RELEASE_URL, MANIFEST_URL, ASSET_URL, RELEASE_URL]
        else:
            with pytest.raises((ValueError, OSError)):
                sync(PATH, baseline, client, github_api_token="test-token")
            assert path.read_text() == UPDATED


def sync_with_manifest(baseline, manifest, digest):
    """Sync a release that has one checksum file and one asset, with the digest from the GitHub API."""

    def respond(request):
        url = str(request.url)
        if url == RELEASE_URL:
            assets = [
                {"id": 11, "name": "fzf.sha256sum", "size": 3, "browser_download_url": MANIFEST_URL, "updated_at": OLD},
                {"id": 12, "name": ASSET_NAME, "size": 3, "browser_download_url": ASSET_URL, "updated_at": OLD}
                | ({} if digest is None else {"digest": digest}),
            ]
            return json_response(release("v0.76.0", assets))
        return httpx2.Response(200, stream=httpx2.ByteStream(manifest.encode() if url == MANIFEST_URL else b"abc"))

    with httpx2.Client(transport=httpx2.MockTransport(respond)) as client:
        sync(PATH, baseline, client)


@pytest.mark.parametrize(
    "manifest",
    [
        f"{'0' * 64}  dist/{ASSET_NAME}\n",
        f"SHA256 ({ASSET_NAME}) = {'0' * 64}\n",
        "<!DOCTYPE html><html><body>Not found</body></html>\n",
        f"{HASH}  {ASSET_NAME.replace('0.76.0', '0.75.0')}\n",
        f"{'0' * 64}  target/release/fzf\n",
    ],
    ids=["other directory", "BSD format", "HTML error page", "older version", "unpacked binary"],
)
def test_checksum_file_must_name_the_asset(checkout, manifest):
    path, baseline = checkout
    path.write_text(UPDATED)
    with pytest.raises(ValueError, match="manifest checksum mismatch"):
        sync_with_manifest(baseline, manifest, f"sha256:{HASH}")
    assert path.read_text() == UPDATED


@pytest.mark.parametrize("listed", [False, True])
@pytest.mark.parametrize("digest", [f"sha256:{'0' * 64}", None, f"sha256:{HASH}"], ids=["wrong", "missing", "correct"])
def test_download_must_match_the_github_digest(checkout, listed, digest):
    path, _ = checkout
    if listed:
        Path(DATA, "bin-updates.toml").write_text(POLICY + 'unpacked_checksum_tools = ["fzf"]\n')
    baseline = commit("Policy") if listed else git("rev-parse", "HEAD")
    path.write_text(UPDATED)
    # Only a listed tool can have a checksum file that does not name the asset. It then needs a digest.
    manifest = f"{'0' * 64}  target/release/fzf\n" if listed else f"{HASH}  {ASSET_NAME}\n"
    if digest == f"sha256:{HASH}" or (digest is None and not listed):
        sync_with_manifest(baseline, manifest, digest)
        assert path.read_text() == UPDATED.replace("a" * 64, HASH)
    else:
        with pytest.raises(ValueError, match="digest mismatch"):
            sync_with_manifest(baseline, manifest, digest)
        assert path.read_text() == UPDATED


@pytest.mark.parametrize(
    "failure", [None, "extra platform", "bad digest", "stale", "metadata", "mode", "mismatch", "nonmerge"]
)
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
    pr_head = commit("Candidate")
    if failure != "nonmerge":
        git("checkout", "-qb", "base", base)
        git("merge", "--no-ff", "-qm", "PR merge", pr_head)
    accepted = guard_accepts("0" * 40 if failure == "mismatch" else pr_head, "renovate/pilot-fzf")
    assert accepted is (failure is None)


def guard_accepts(pr_head, branch):
    guard = ROOT / "src/python/bin_updater/bin_updater/catalog_guard.py"
    command = [sys.executable, "-I", str(guard), "--pr-head", pr_head]
    env = os.environ | {"GITHUB_HEAD_REF": branch}
    return subprocess.run(command, check=False, capture_output=True, text=True, env=env).returncode == 0


ANNOTATED = PIN.replace(
    'version = "0.75.0"',
    "# renovate: datasource=github-releases depName=junegunn/fzf "
    r"extractVersion=^v(?<version>[0-9]{1,9}\.[0-9]{1,9}\.[0-9]{1,9})$"
    '\nversion = "0.75.0"',
)
MANUAL_EDITS = {
    "comment": (ANNOTATED + "# Reviewed.\n", True),
    "metadata": (ANNOTATED.replace("junegunn/fzf", "example/fzf"), True),
    "deleted": (None, True),
    "new version and checksum": (ANNOTATED.replace('"0.75.0"', '"0.76.0"').replace("a" * 64, HASH), True),
    "new version, old checksum": (ANNOTATED.replace('"0.75.0"', '"0.76.0"'), False),
    "platform without checksum": (
        ANNOTATED.replace("[bin.fzf.github_releases.checksums]", 'x = "x"\n[bin.fzf.github_releases.checksums]'),
        False,
    ),
    "bad checksum": (ANNOTATED.replace("a" * 64, "deadbeef"), False),
    "annotation for another repo": (ANNOTATED.replace("depName=junegunn", "depName=example"), False),
}


@pytest.mark.parametrize("branch", ["dotfiles-1-edit", "renovate/pilot-fzf", "automation/bin-update-fzf", ""])
@pytest.mark.parametrize("edit", [*MANUAL_EDITS, "new catalog"])
def test_only_reviewed_branches_can_edit_metadata(checkout, branch, edit):
    path, _ = checkout
    path.write_text(ANNOTATED)
    base = commit("Annotated catalog")
    content, valid = MANUAL_EDITS.get(edit, (None, True))
    if edit == "new catalog":
        path.with_name("other.toml").write_text(ANNOTATED.replace("bin.fzf", "bin.other"))
    elif content is None:
        path.unlink()
    else:
        path.write_text(content)
    pr_head = commit("Edit")
    git("checkout", "-qb", "base", base)
    git("merge", "--no-ff", "-qm", "PR merge", pr_head)
    # An updater can only change a version together with its checksums.
    expected = valid if branch == "dotfiles-1-edit" else edit == "new version and checksum"
    assert guard_accepts(pr_head, branch) is expected


@pytest.mark.parametrize("path", sorted((*ROOT.glob(f"{DATA}/bin/*.toml"), *ROOT.glob(f"{DATA}/ai/plugins/*.toml"))))
def test_catalog_annotations_match_metadata(path):
    validate_annotation(path.relative_to(ROOT).as_posix(), path.read_text())


@pytest.mark.parametrize("github_api_token", [None, "test-token"])
def test_plugin_sync_preserves_review_comments(checkout, github_api_token):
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
    base = commit("Trusted plugin pin")
    candidate = old.replace('version = "0.2.0"', 'version = "0.3.0"')
    path.write_text(candidate)
    api = "https://api.github.com/repos/google/elephant-goldfish-model"
    ref = "2" * 40
    annotated_tag = "3" * 40
    archive = f"https://codeload.github.com/google/elephant-goldfish-model/tar.gz/{ref}"
    responses = {
        f"{api}/releases/tags/v0.3.0": release("v0.3.0"),
        f"{api}/git/ref/tags/v0.3.0": {"object": {"sha": annotated_tag, "type": "tag"}},
        f"{api}/git/tags/{annotated_tag}": {"object": {"sha": ref, "type": "commit"}},
        f"{api}/commits/{ref}": {"sha": ref, "commit": {"committer": {"date": OLD}}},
    }

    def respond(request):
        url = str(request.url)
        expected_auth = "Bearer test-token" if github_api_token and url in responses else None
        assert request.headers.get("authorization") == expected_auth
        body = b"abc" if url == archive else json.dumps(responses[url]).encode()
        return httpx2.Response(200, stream=httpx2.ByteStream(body))

    with httpx2.Client(transport=httpx2.MockTransport(respond)) as client:
        sync(path.as_posix(), base, client, github_api_token=github_api_token)
    assert path.read_text() == candidate.replace("1" * 40, ref).replace("a" * 64, HASH)
    path.write_text(path.read_text().replace("# Reviewed at v0.2.0.", "# Reviewed at v0.3.0."))
    head = commit("Retagged review")
    with pytest.raises(ValueError, match="Unexpected source edits"):
        validate_diff(base, head)


def test_multiversion_catalog_fails_closed(checkout):
    path, _ = checkout
    before = PIN + '\n[bin.fzf.another]\nversion = "1.0.0"\n'
    path.write_text(before)
    baseline = commit("Multiple versions")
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
    baseline = commit("Trusted Claude catalog")
    revised = old.replace('version = "2.1.346"', 'version = "2.1.347"')
    assert revised != old
    path.write_text(revised)
    api = "https://api.github.com/repos/anthropics/claude-code/releases/tags/v2.1.347"
    redirected_api = f"{api}?redirected=1"
    vendor = "https://downloads.claude.ai/claude-code-releases/2.1.347"
    contacted = []

    def respond(request):
        url = str(request.url)
        contacted.append(url)
        assert request.headers.get("authorization") == ("Bearer test-token" if url == api else None)
        assert "cookie" not in request.headers
        if url == api:
            return httpx2.Response(302, headers={"location": redirected_api})
        if url == redirected_api:
            return json_response(release("v2.1.347"))
        if url == f"{vendor}/manifest.json":
            body = {"version": "2.1.347", "platforms": {"darwin-arm64": {"binary": "claude", "checksum": HASH}}}
            return json_response(body)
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
        sync(path.as_posix(), baseline, client, github_api_token="test-token")
    assert contacted[-1] == f"{vendor}/asset"
    assert path.read_text() == revised


def test_manual_chafa_update_uses_trusted_checksum_platforms(checkout):
    path = Path(DATA, "bin/chafa.toml")
    content = (ROOT / path).read_text()
    path.write_text(content)
    baseline = commit("Trusted Chafa catalog")
    trusted = tomllib.loads(content)["bin"]["chafa"]
    version = trusted["version"]
    checksum = trusted["direct_release"]["checksums"]["linux_amd64"]
    candidate = content.replace(f'version = "{version}"', 'version = "999.0.0"').replace(checksum, HASH)
    path.write_text(candidate)
    validate_diff(baseline, commit("Manual Chafa update"))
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
        "python": ("python-version", "python", ""),
        "bun": ("github-releases", "oven-sh/bun", "bun-v"),
        "node": ("node-version", "node", "v"),
        "uv": ("github-releases", "astral-sh/uv", ""),
        "ollama": ("github-releases", "ollama/ollama", "v"),
    }
    assert set(tools) == set(expected)
    assert content.count("# renovate:") == len(expected)
    for tool, (datasource, repo, tag_prefix) in expected.items():
        version = tools[tool]["version"]
        tag = tag_prefix + version
        annotation, pin = content.split(f"[mise.global_tools.{tool}]\n", 1)[1].splitlines()[:2]
        prefix = f"# renovate: datasource={datasource} depName={repo} extractVersion="
        assert annotation.strip().startswith(prefix)
        assert pin.strip() == f'version = "{tools[tool]["version"]}"'
        pattern = annotation.strip().removeprefix(prefix).replace("(?<version>", "(?P<version>")
        match = re.fullmatch(pattern, tag)
        assert match and match["version"] == version


def respond_with_release(request):
    url = str(request.url)
    if url == RELEASE_URL:
        asset = {"id": 12, "name": ASSET_NAME, "size": 3, "browser_download_url": ASSET_URL, "updated_at": OLD}
        return json_response(release("v0.76.0", [asset]))
    assert url == ASSET_URL
    return httpx2.Response(200, stream=httpx2.ByteStream(b"abc"))


@pytest.mark.parametrize(
    ("candidate", "expected"),
    [
        (UPDATED, UPDATED.replace("a" * 64, HASH)),
        (UPDATED.replace("junegunn/fzf", "example/wrong"), UPDATED.replace("a" * 64, HASH)),
        (UPDATED.replace("a" * 64, "b" * 64), UPDATED.replace("a" * 64, HASH)),
        (UPDATED.replace("a" * 64, HASH), None),
    ],
    ids=["version only", "changed source", "wrong checksum", "already complete"],
)
def test_renovate_branch_gets_trusted_catalog_with_verified_checksums(checkout, candidate, expected):
    path, baseline = checkout
    path.write_text(candidate)
    head = commit("Update fzf")
    git("update-ref", "refs/remotes/origin/renovate/pilot-fzf", head)
    git("update-ref", "refs/remotes/origin/someone/else", head)
    git("reset", "-q", "--hard", baseline)

    assert changed_catalogs(baseline) == [("renovate/pilot-fzf", head, PATH)]
    with httpx2.Client(transport=httpx2.MockTransport(respond_with_release)) as client:
        assert fill_catalog(baseline, head, PATH, client, None) == expected
    assert path.read_text() == PIN


@pytest.mark.parametrize("failure", [None, "extra edit", "main branch", "other path", "newer version on branch"])
def test_only_a_verified_catalog_goes_to_its_renovate_branch(checkout, monkeypatch, failure):
    _, baseline = checkout
    update: renovate_publish.Update = {
        "branch": "renovate/pilot-fzf",
        "path": PATH,
        "content": UPDATED.replace("a" * 64, HASH),
    }
    on_branch = UPDATED
    if failure == "extra edit":
        update["content"] = update["content"].replace("junegunn/fzf", "example/wrong")
    if failure == "main branch":
        update["branch"] = "main"
    if failure == "other path":
        update["path"] = ".github/workflows/ci.yml"
    if failure == "newer version on branch":
        on_branch = PIN.replace("0.75.0", "0.77.0")
    writes = []

    def gh_api(*_args, body=None):
        if body is not None:
            writes.append(body)
        return {"content": base64.b64encode(on_branch.encode()).decode(), "sha": "blob"}

    monkeypatch.setattr(renovate_publish, "gh_api", gh_api)
    if failure is not None:
        with pytest.raises(ValueError):
            renovate_publish.publish(update, baseline, "owner/repo")
        assert writes == []
        return
    renovate_publish.publish(update, baseline, "owner/repo")
    assert [(body["branch"], base64.b64decode(body["content"]).decode()) for body in writes] == [
        ("renovate/pilot-fzf", update["content"])
    ]


def test_renovate_updates_each_mise_tool():
    rules = json.loads((ROOT / "src/renovate/config-live.json").read_text())["force"]["packageRules"]
    path = f"{DATA}/mise_global_tools.toml"
    disabled = next(r for r in rules if r.get("enabled") is False and path in r["matchFileNames"])
    renovate = {name.removeprefix("!") for name in disabled["matchDepNames"]}
    source = (ROOT / path).read_text()
    for tool in tomllib.loads(source)["mise"]["global_tools"]:
        annotation = source.split(f"[mise.global_tools.{tool}]\n", 1)[1].splitlines()[0]
        dependency = annotation.split("depName=")[1].split()[0]
        assert dependency in renovate, tool


def test_renovate_updates_each_repository_mise_tool_after_the_cooldown():
    rules = json.loads((ROOT / "src/renovate/config-live.json").read_text())["force"]["packageRules"]
    path = ".mise/config.toml"

    def applies(rule: dict[str, Any], tool: str) -> bool:
        names = rule.get("matchDepNames", [tool])
        return (
            path in rule.get("matchFileNames", [path])
            and "mise" in rule.get("matchManagers", ["mise"])
            and f"!{tool}" not in names
            and (tool in names or all(name.startswith("!") for name in names))
        )

    for tool in tomllib.loads((ROOT / path).read_text())["tools"]:
        # Renovate merges the rules that match, and the last value wins.
        settings = {key: value for rule in rules if applies(rule, tool) for key, value in rule.items()}
        assert settings.get("enabled", True), tool
        assert settings["minimumReleaseAge"] == "21d", tool
        assert settings["minimumReleaseAgeBehaviour"] == "timestamp-required", tool


PLUGIN_PATH = f"{DATA}/ai/plugins/demo.toml"
PLUGIN_PIN = f"""[ai.plugins.demo]
version = "1.0.0"
repo = "example/demo"
# Reviewed at v1.0.0.
ref = "{"1" * 40}"
sha256 = "{"a" * 64}"
"""


@pytest.mark.parametrize("failure", [None, "changed repo", "changed comment", "unchanged commit"])
def test_renovate_plugin_pin_gets_its_commit_and_checksum_together(checkout, monkeypatch, failure):
    Path(PLUGIN_PATH).parent.mkdir(parents=True)
    Path(PLUGIN_PATH).write_text(PLUGIN_PIN)
    baseline = commit("Trusted plugin pin")
    version_only = PLUGIN_PIN.replace('version = "1.0.0"', 'version = "1.1.0"')
    Path(PLUGIN_PATH).write_text(version_only)
    head = commit("Update demo")
    git("update-ref", "refs/remotes/origin/renovate/pilot-example-demo", head)
    git("reset", "-q", "--hard", baseline)
    ref = "2" * 40
    api = "https://api.github.com/repos/example/demo"
    responses = {
        f"{api}/releases/tags/v1.1.0": release("v1.1.0"),
        f"{api}/git/ref/tags/v1.1.0": {"object": {"sha": ref, "type": "commit"}},
        f"{api}/commits/{ref}": {"sha": ref, "commit": {"committer": {"date": OLD}}},
    }

    def respond(request):
        url = str(request.url)
        body = json.dumps(responses[url]).encode() if url in responses else b"abc"
        assert url in responses or url == f"https://codeload.github.com/example/demo/tar.gz/{ref}"
        return httpx2.Response(200, stream=httpx2.ByteStream(body))

    assert changed_catalogs(baseline) == [("renovate/pilot-example-demo", head, PLUGIN_PATH)]
    with httpx2.Client(transport=httpx2.MockTransport(respond)) as client:
        content = fill_catalog(baseline, head, PLUGIN_PATH, client, None)
    assert content == version_only.replace("1" * 40, ref).replace("a" * 64, HASH)

    # A later run must keep the commit that is already on the branch, also when the tag moves.
    for pinned in (ref, "3" * 40):
        git("checkout", "-q", "--detach", head)
        Path(PLUGIN_PATH).write_text(content.replace(ref, pinned))
        filled = commit("Fill demo")
        git("checkout", "-q", "--detach", baseline)
        with httpx2.Client(transport=httpx2.MockTransport(respond)) as client:
            if pinned == ref:
                assert fill_catalog(baseline, filled, PLUGIN_PATH, client, None) is None
            else:
                with pytest.raises(ValueError, match="tag moved"):
                    fill_catalog(baseline, filled, PLUGIN_PATH, client, None)
        assert Path(PLUGIN_PATH).read_text() == PLUGIN_PIN

    edits = {
        "changed repo": ("example/demo", "example/other"),
        "changed comment": ("Reviewed at v1.0.0", "Reviewed at v1.1.0"),
        "unchanged commit": (ref, "1" * 40),
    }
    update: renovate_publish.Update = {
        "branch": "renovate/pilot-example-demo",
        "path": PLUGIN_PATH,
        "content": content.replace(*edits[failure]) if failure else content,
    }
    writes = []

    def gh_api(*_args, body=None):
        if body is not None:
            writes.append(base64.b64decode(body["content"]).decode())
        return {"content": base64.b64encode(version_only.encode()).decode(), "sha": "blob"}

    monkeypatch.setattr(renovate_publish, "gh_api", gh_api)
    if failure:
        with pytest.raises(ValueError):
            renovate_publish.publish(update, baseline, "owner/repo")
    else:
        renovate_publish.publish(update, baseline, "owner/repo")
    assert writes == ([] if failure else [content])


def catalog_path(name):
    plugin = name.removeprefix("ai-plugin-")
    return f"{DATA}/bin/{name}.toml" if plugin == name else f"{DATA}/ai/plugins/{plugin}.toml"


def test_each_catalog_has_one_updater():
    live = json.loads((ROOT / "src/renovate/config-live.json").read_text())["force"]["includePaths"]
    policy = tomllib.loads((ROOT / DATA / "bin-updates.toml").read_text())["bin_updates"]
    assert {path for path in live if path.startswith((f"{DATA}/bin/", f"{DATA}/ai/plugins/"))} == {
        catalog_path(name) for name in policy["renovate_tools"]
    }


def test_renovate_and_the_checksum_job_use_the_same_cooldown():
    rules = json.loads((ROOT / "src/renovate/config-live.json").read_text())["force"]["packageRules"]
    policy = tomllib.loads((ROOT / DATA / "bin-updates.toml").read_text())["bin_updates"]
    for name in policy["renovate_tools"]:
        path = catalog_path(name)
        # Renovate applies the rules in order, so the last match wins.
        ages = [
            rule["minimumReleaseAge"]
            for rule in rules
            if "minimumReleaseAge" in rule and any(fnmatch(path, glob) for glob in rule.get("matchFileNames", []))
        ]
        assert ages[-1] == configured_age(policy, name), name


@pytest.mark.parametrize("path", KIT_CATALOGS)
def test_kit_catalog_requires_both_new_checksums(path):
    before = (ROOT / path).read_text()
    validate_annotation(path, before)
    pin = tomllib.loads(before)["bin"][KIT_CATALOGS[path]]
    version = pin["version"]
    prefix, patch = version.rsplit(".", 1)
    new = f"{prefix}.{int(patch) + 1}"
    candidate = before.replace(version, new)
    for index, sha in enumerate(pin["github_releases"]["checksums"].values()):
        with pytest.raises(ValueError, match="Stale kit checksum"):
            validate_update(path, before, candidate)
        candidate = candidate.replace(sha, str(index) * 64)
    assert validate_update(path, before, candidate) == new


def test_renovate_extracts_each_kit_pin_once():
    config = json.loads((ROOT / ".github/renovate.json").read_text())
    live = json.loads((ROOT / "src/renovate/config-live.json").read_text())["force"]
    expected = {
        ".sbx/kit/Dockerfile": ["mise", "twpayne/chezmoi", "astral-sh/uv", "python"],
        f"{KITS}/personal-base/Dockerfile": ["mise", "twpayne/chezmoi"],
        f"{KITS}/chromium-headless/Dockerfile": ["chrome-headless-shell"],
        f"{KITS}/beads/Dockerfile": [],
        f"{KITS}/dolt/Dockerfile": [],
    }
    (docker,) = (manager for manager in config["customManagers"] if manager.get("datasourceTemplate") == "docker")
    assert docker["packageNameTemplate"] == "docker.io/library/debian"
    assert docker["versioningTemplate"] == "exact"  # The Docker version parser rejects nonnumeric tags.
    for path, deps in expected.items():
        deps.append("public.ecr.aws/docker/library/debian")
        rules = [rule for rule in live["packageRules"] if any(fnmatch(path, g) for g in rule.get("matchFileNames", []))]
        assert rules[-1]["minimumReleaseAge"] == "21d"
        assert rules[-1]["minimumReleaseAgeBehaviour"] == "timestamp-required"
    for path in KIT_CATALOGS:
        expected[path] = [
            tomllib.loads((ROOT / path).read_text())["bin"][KIT_CATALOGS[path]]["github_releases"]["repo"]
        ]
    for path, deps in expected.items():
        for pilot in (config, live):
            assert any(fnmatch(path, glob) for glob in pilot["includePaths"])
        found = []
        for manager in config["customManagers"]:
            if any(fnmatch(path, glob) for glob in manager["managerFilePatterns"]):
                for pattern in manager["matchStrings"]:
                    found.extend(
                        m["depName"] for m in re.finditer(pattern.replace("(?<", "(?P<"), (ROOT / path).read_text())
                    )
        assert sorted(found) == sorted(deps)
