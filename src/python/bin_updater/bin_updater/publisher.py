"""Validate data from the binary updater and publish catalog-only pull requests."""

import json
import os
import re
import subprocess
import sys
import tempfile
import tomllib
from functools import cache
from pathlib import Path
from typing import Annotated, Any, NoReturn
from urllib.parse import quote

import typer

from bin_updater.auto_merge import (
    AutoMergePolicy,
    TargetKind,
    UpdateCandidate,
    evaluate_update,
    parse_auto_merge_policy,
)
from bin_updater.cooldown import is_release_mature, parse_cooldown_to_seconds
from bin_updater.plugins import DEFAULT_PLUGIN_DIR, NAME_PREFIX, retag_comments
from bin_updater.policy import configured_age, load_policy
from bin_updater.pr_summary import (
    RELEASE_NOTES_CLOSE,
    RELEASE_NOTES_OPEN,
    release_notes_details,
    update_table,
    update_title,
)

app = typer.Typer(help="Validate data from the binary updater and publish catalog-only pull requests.")

CATALOGS = Path("src/chezmoi/.chezmoidata/bin")
TOOL = re.compile(r"[a-z0-9][a-z0-9_-]*")
VERSION = re.compile(r"v?[0-9]{1,9}(?:\.[0-9]{1,9}){1,5}")
CHECKSUM = re.compile(r"[0-9a-f]{64}")
PR_BODY_LIMIT = 65536
ARTIFACT_LIMITS = {".toml": 512_000, ".json": 8 * 1024 * 1024}
AT_SIGN = re.compile(r"@|&(?:commat;|#(?:0*64(?![0-9])|[xX]0*40(?![0-9a-fA-F]));?)")
NOTE_TOKEN = re.compile(
    r"(?P<url>https?://[a-zA-Z0-9.\-]+(?::[0-9]+)?/[^\s<>\[\]()?#]*)"
    r"|(?<![^\s(])@(?P<login>[a-zA-Z0-9](?:-?[a-zA-Z0-9]){0,38})(?![\w/@-]|\.[a-zA-Z0-9]|\[bot\])"
    rf"|{AT_SIGN.pattern}"
)
OID = re.compile(r"[0-9a-f]{40}")


def _fail(message: str) -> NoReturn:
    typer.echo(f"Error: {message}", err=True)
    raise typer.Exit(code=2)


@cache
def update_policy() -> dict[str, Any]:
    return dict(load_policy())


def mise_tools() -> dict[str, Any]:
    return dict(update_policy()["mise"])


def mute_mentions(body: str) -> str:
    def replace(match: re.Match[str]) -> str:
        if match.group("url"):
            # A malformed link can expose its path as text. Keep at signs inert there too.
            return AT_SIGN.sub("%40", match[0])
        if login := match.group("login"):
            return f"[{login}](https://github.com/{login})"
        return "@\u200b"

    return NOTE_TOKEN.sub(replace, body)


def truncate_preview(body: str, limit: int) -> str:
    # Reserve room for the closing tag when the preview ends inside the notes.
    before, opening, section = body.partition(f"\n\n{RELEASE_NOTES_OPEN}\n\n")
    notes, closing, after = section.rpartition(f"\n\n{RELEASE_NOTES_CLOSE}")
    if not opening or not closing:
        return body[:limit].rstrip()
    remaining = limit - len(before) - len(opening) - len(closing)
    if remaining <= 0:
        return before[:limit].rstrip()
    notes_preview = notes[:remaining].rstrip()
    footer_preview = after[: max(0, remaining - len(notes))].rstrip()
    return f"{before}{opening}{notes_preview}{closing}{footer_preview}"


def version_key(version: object) -> tuple[int, ...]:
    if not isinstance(version, str) or not VERSION.fullmatch(version):
        raise ValueError("Unsupported version format")
    parts = tuple(map(int, version.removeprefix("v").split(".")))
    return parts + (0,) * (6 - len(parts))


def catalog_path(name: str) -> Path:
    if name.startswith(NAME_PREFIX):
        return DEFAULT_PLUGIN_DIR / f"{name.removeprefix(NAME_PREFIX)}.toml"
    tool = name.removeprefix("mise-")
    return CATALOGS / f"{'mise' if name.startswith('mise-') and tool in mise_tools() else name}.toml"


def catalog_fields(document: dict[str, Any], name: str) -> tuple[dict[str, Any], str, dict[str, Any]]:
    tool = document["bin"][name]
    source = "direct_release" if tool.get("updater", {}).get("source") == "claude" else "github_releases"
    return tool, source, tool[source]


def upstream_notes(original: str, name: str, new: str) -> str:
    if name.startswith(NAME_PREFIX):
        return f"https://github.com/{quote(plugin_fields(tomllib.loads(original), name)['repo'], safe='/')}/releases"
    if name.startswith("mise-") and (tool := name.removeprefix("mise-")) in mise_tools():
        return str(mise_tools()[tool]["release_notes_url"]).format(version=new)
    fields, source, release = catalog_fields(tomllib.loads(original), name)
    metadata = fields["updater"] if source == "direct_release" else release
    return f"https://github.com/{quote(metadata['repo'], safe='/')}/releases"


def mise_version_key(tool: str, version: object) -> tuple[int, ...]:
    pattern = mise_tools()[tool]["version_pattern"]
    match = re.fullmatch(pattern, version) if isinstance(version, str) else None
    if match is None:
        raise ValueError("Expected a stable version within the supported mise release series")
    numeric = ".".join(match.groups()) if match.groups() else version
    return version_key(numeric)


def with_mise_version(document: dict[str, Any], tool: str, version: str) -> tuple[str, dict[str, dict[str, str]]]:
    fields = document["mise"]["global_tools"][tool]
    old_version = fields["version"]
    fields["version"] = version
    return old_version, {f"mise.global_tools.{tool}": {"version": version}}


def approved_catalog(base: str, candidate: str, name: str) -> tuple[str, str, str]:
    original = tomllib.loads(base)
    proposed = tomllib.loads(candidate)
    tool = name.removeprefix("mise-")
    if name.startswith("mise-") and tool in mise_tools():
        new = proposed["mise"]["global_tools"][tool]["version"]
        old, replacements = with_mise_version(original, tool, new)
        if mise_version_key(tool, new) <= mise_version_key(tool, old):
            raise ValueError("Expected a forward mise version")
        if original != proposed:
            raise ValueError("Catalog edit exceeds the selected mise version field")
        return rebuild_catalog(base, original, replacements), old, new
    if name.startswith(NAME_PREFIX):
        return approved_plugin_catalog(base, original, proposed, name)
    return approved_binary_catalog(base, original, proposed, name)


def plugin_fields(document: dict[str, Any], name: str) -> dict[str, Any]:
    return dict(document["ai"]["plugins"][name.removeprefix(NAME_PREFIX)])


def approved_plugin_catalog(
    base: str, original: dict[str, Any], proposed: dict[str, Any], name: str
) -> tuple[str, str, str]:
    key = name.removeprefix(NAME_PREFIX)
    old = original["ai"]["plugins"][key]
    new = proposed["ai"]["plugins"][key]
    old_version, new_version = old["version"], new["version"]
    if (
        version_key(new_version) <= version_key(old_version)
        or old_version.startswith("v") != new_version.startswith("v")
        or not isinstance(new["ref"], str)
        or not OID.fullmatch(new["ref"])
        or not isinstance(new["sha256"], str)
        or not CHECKSUM.fullmatch(new["sha256"])
    ):
        raise ValueError("Expected a forward version with a commit and SHA-256 checksum")
    old.update(version=new_version, ref=new["ref"], sha256=new["sha256"])
    if original != proposed:
        raise ValueError("Catalog edit exceeds version, ref, and checksum fields")
    replacements = {f"ai.plugins.{key}": {field: new[field] for field in ("version", "ref", "sha256")}}
    text = retag_comments(base, old_version, new_version)
    return rebuild_catalog(text, original, replacements), old_version, new_version


def approved_binary_catalog(
    base: str, original: dict[str, Any], proposed: dict[str, Any], name: str
) -> tuple[str, str, str]:
    old, source, release = catalog_fields(original, name)
    new, _, new_release = catalog_fields(proposed, name)
    old_version = old["version"]
    new_version = new["version"]
    if version_key(new_version) <= version_key(old_version) or old_version.startswith("v") != new_version.startswith(
        "v"
    ):
        raise ValueError("Expected a forward version with the existing prefix convention")
    hashes = new_release["checksums"]
    if (
        not isinstance(hashes, dict)
        or not release["platforms"]
        or set(hashes) != set(release["platforms"])
        or any(not isinstance(digest, str) or not CHECKSUM.fullmatch(digest) for digest in hashes.values())
    ):
        raise ValueError("Expected a SHA-256 checksum for each configured platform")
    old["version"] = new_version
    release["checksums"] = hashes
    if original != proposed:
        raise ValueError("Catalog edit exceeds version and checksum fields")

    replacements = {f"bin.{name}": {"version": new_version}, f"bin.{name}.{source}.checksums": hashes.copy()}
    return rebuild_catalog(base, original, replacements), old_version, new_version


def rebuild_catalog(base: str, expected: dict[str, Any], replacements: dict[str, dict[str, str]]) -> str:
    # Rebuild from trusted bytes so generated TOML syntax never reaches Git.
    table = ""
    lines = []
    for line in base.splitlines(keepends=True):
        header = re.fullmatch(r"\s*\[([^\[\]]+)\]\s*(?:#.*)?\n?", line)
        if header:
            table = header[1]
        assignment = re.fullmatch(r'([ \t]*([\w-]+)[ \t]*=[ \t]*)"[^"]*"([^\n]*)(\n?)', line)
        fields = replacements.get(table, {})
        if assignment and assignment[2] in fields:
            lines.append(f'{assignment[1]}"{fields.pop(assignment[2])}"{assignment[3]}{assignment[4]}')
        else:
            lines.append(line)
    rebuilt = "".join(lines)
    if any(replacements.values()) or tomllib.loads(rebuilt) != expected:
        raise ValueError("Unsupported trusted catalog layout")
    return rebuilt


def command(*args: str, stdin: str | None = None, env: dict[str, str] | None = None) -> str:
    return subprocess.run(args, input=stdin, env=env, text=True, stdout=subprocess.PIPE, check=True).stdout


def remote_tip(ref: str) -> str:
    output = command("git", "ls-remote", "--refs", "origin", ref)
    if not output:
        return ""
    sha, found_ref = output.strip().split("\t")
    if found_ref != ref or not OID.fullmatch(sha):
        raise ValueError("Unexpected remote ref")
    return sha


def update_branch(
    name: str,
    catalog: Path,
    approved: str,
    title: str,
    base: str,
    directory: Path,
    expected_pr_head: str | None = None,
) -> tuple[str, str]:
    branch = f"automation/bin-update-{name}"
    ref = f"refs/heads/{branch}"
    inspected = remote_tip(ref)
    if expected_pr_head is not None and inspected != expected_pr_head:
        raise ValueError("Existing PR head changed before branch update")
    if inspected:
        command("git", "fetch", "--no-tags", "origin", ref)
        if command("git", "rev-parse", "FETCH_HEAD").strip() != inspected:
            raise ValueError("Update branch changed while inspecting it")
        common = command("git", "merge-base", base, inspected).strip()
        if command("git", "diff", "--name-only", common, inspected).splitlines() != [catalog.as_posix()]:
            raise ValueError("Existing update branch contains unrelated changes")
        tree_entry = command("git", "ls-tree", inspected, "--", str(catalog))
        if not tree_entry.startswith("100644 blob "):
            raise ValueError("Existing catalog is not a regular file with the expected mode")
        previous = command("git", "show", f"{common}:{catalog}")
        existing = command("git", "show", f"{inspected}:{catalog}")
        if approved_catalog(previous, existing, name)[0] != existing:
            raise ValueError("Existing update branch does not contain a validated catalog")
        if common == base and existing == approved:
            return branch, inspected

    if remote_tip("refs/heads/main") != base:
        raise ValueError("Main changed after generation")
    index_env = {**os.environ, "GIT_INDEX_FILE": str(directory / "index")}
    command("git", "read-tree", base, env=index_env)
    blob = command("git", "hash-object", "-w", "--stdin", stdin=approved).strip()
    command("git", "update-index", "--cacheinfo", f"100644,{blob},{catalog}", env=index_env)
    tree = command("git", "write-tree", env=index_env).strip()
    if command("git", "diff", "--name-only", base, tree).splitlines() != [catalog.as_posix()]:
        raise ValueError("Candidate commit contains unexpected changes")
    commit = command(
        "git",
        "-c",
        "user.name=github-actions[bot]",
        "-c",
        "user.email=41898282+github-actions[bot]@users.noreply.github.com",
        "commit-tree",
        tree,
        "-p",
        base,
        "-m",
        title,
    ).strip()
    command(
        "git",
        "-c",
        "credential.helper=",
        "-c",
        "credential.helper=!gh auth git-credential",
        "push",
        f"--force-with-lease={ref}:{inspected}",
        "origin",
        f"{commit}:{ref}",
    )
    return branch, commit


def open_pr(repo: str, branch: str) -> dict[str, Any] | None:
    prs = json.loads(
        command(
            "gh",
            "api",
            "--method",
            "GET",
            f"repos/{repo}/pulls",
            "-f",
            "state=open",
            "-f",
            "base=main",
            "-f",
            f"head={repo.split('/', maxsplit=1)[0]}:{branch}",
        )
    )
    if not prs:
        return None
    if len(prs) != 1 or prs[0]["auto_merge"] is not None:
        raise ValueError("Existing update branch has an ambiguous PR or pending automatic merge")
    return dict(prs[0])


def _target_kind(name: str) -> TargetKind:
    if name.startswith(NAME_PREFIX):
        return "ai_plugin"
    if name.startswith("mise-") and name.removeprefix("mise-") in mise_tools():
        return "mise"
    return "bin"


def _load_auto_merge_policy() -> AutoMergePolicy | None:
    if "auto_merge" not in update_policy():
        return None
    raw = update_policy()["auto_merge"]
    if not isinstance(raw, dict):
        raise ValueError("Expected an auto_merge table in bin_updates policy")
    policy = parse_auto_merge_policy(raw)
    return None if policy.mode == "off" else policy


def _report_auto_merge_decision(policy: AutoMergePolicy | None, name: str, old: str, new: str) -> None:
    if policy is None:
        return
    decision = evaluate_update(
        policy,
        UpdateCandidate(target=_target_kind(name), name=name, old_version=old, new_version=new),
    )
    line = decision.format_line()
    print(line)
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path is not None and summary_path != "":
        with Path(summary_path).open("a", encoding="utf-8") as summary:
            summary.write(f"- `{name}`: {line}\n")


def publish(name: str, artifact: Path, base: str, repo: str) -> None:
    auto_merge_policy = _load_auto_merge_policy()
    catalog = catalog_path(name)
    original = command("git", "show", f"{base}:{catalog}")
    updated = (artifact / f"{name}.toml").read_text(encoding="utf-8")
    approved, old, new = approved_catalog(original, updated, name)
    report = json.loads((artifact / f"{name}.json").read_text(encoding="utf-8"))
    title = update_title(name, old, new)
    if not isinstance(report, list) or len(report) != 1 or not isinstance(report[0], dict):
        raise ValueError("Expected one update report")
    row = report[0]
    body = row.get("pr_body")
    if (
        row.get("changed") is not True
        or row.get("error") is not None
        or row.get("tool_name") != name
        or row.get("old_version") != old
        or row.get("new_version") != new
        or row.get("pr_title") != title
        or not isinstance(body, str)
        or not body
    ):
        raise ValueError("Update report does not match the catalog")
    preview = mute_mentions(body)
    if len(preview) > PR_BODY_LIMIT:
        # Put the link before the notes so cut Markdown cannot hide it.
        url = upstream_notes(original, name, new)
        intro = f"Release notes preview. [Read the full upstream release notes]({url}).\n\n"
        preview = intro + truncate_preview(preview, PR_BODY_LIMIT - len(intro))
    body = preview
    branch = f"automation/bin-update-{name}"
    prior = open_pr(repo, branch)
    with tempfile.TemporaryDirectory() as temp:
        directory = Path(temp)
        branch, head = update_branch(
            name, catalog, approved, title, base, directory, prior["head"]["sha"] if prior is not None else None
        )
        if remote_tip(f"refs/heads/{branch}") != head or remote_tip("refs/heads/main") != base:
            raise ValueError("PR base or head changed before publication")
        current = open_pr(repo, branch)
        if current is not None:
            if current["head"]["sha"] != head or (prior is not None and prior["number"] != current["number"]):
                raise ValueError("Existing PR changed before publication")
            payload = json.dumps({"title": title, "body": body})
            command(
                "gh",
                "api",
                "--method",
                "PATCH",
                f"repos/{repo}/pulls/{current['number']}",
                "--input",
                "-",
                stdin=payload,
            )
        elif prior is not None:
            raise ValueError("Existing PR closed before publication")
        else:
            body_file = directory / "body.md"
            body_file.write_text(body, encoding="utf-8")
            command(
                "gh",
                "pr",
                "create",
                "--repo",
                repo,
                "--base",
                "main",
                "--head",
                branch,
                "--title",
                title,
                "--body-file",
                str(body_file),
            )
    _report_auto_merge_decision(auto_merge_policy, name, old, new)


def generate_mise_updates(artifact: Path, target: str) -> None:
    source = command("git", "show", f"HEAD:{CATALOGS / 'mise.toml'}")
    tools = tuple(mise_tools()) if target == "all" else (target.removeprefix("mise-"),)
    for tool in tools:
        name = f"mise-{tool}"
        try:
            policy = mise_tools()[tool]
            document = tomllib.loads(source)
            age = configured_age(update_policy(), name, mise=True)
            cooldown = parse_cooldown_to_seconds(age)
            age_arg = f"{cooldown // 86400}d"
            releases = json.loads(
                command("mise", "ls-remote", "--json", "--minimum-release-age", age_arg, policy["request"])
            )
            old = document["mise"]["global_tools"][tool]["version"]
            old_key = mise_version_key(tool, old)
            candidates = []
            for row in releases:
                version = row["version"]
                published_at = row.get("created_at")
                if row.get("prerelease") is True or not isinstance(published_at, str):
                    continue
                try:
                    key = mise_version_key(tool, version)
                    if key > old_key and is_release_mature(published_at, cooldown):
                        candidates.append((key, version, published_at))
                except ValueError:
                    continue
            if not candidates:
                continue
            _, new, published_at = max(candidates)
            _, replacements = with_mise_version(document, tool, new)
            updated = rebuild_catalog(source, document, replacements)
            title = update_title(name, old, new)
            notes_url = policy["release_notes_url"].format(version=new)
            table = update_table(old, new, published_at, cooldown)
            notes = release_notes_details(f"[Read the upstream release notes]({notes_url})")
            report = [
                {
                    "tool_name": name,
                    "changed": True,
                    "old_version": old,
                    "new_version": new,
                    "pr_title": title,
                    "pr_body": f"{table}\n\n{notes}\n",
                }
            ]
            (artifact / f"{name}.toml").write_text(updated, encoding="utf-8")
            (artifact / f"{name}.json").write_text(json.dumps(report), encoding="utf-8")
        except (ValueError, KeyError, OSError, subprocess.CalledProcessError) as error:
            print(f"Generation failed for {name}: {error}", file=sys.stderr)
            with (artifact / "failures.txt").open("a", encoding="utf-8") as log:
                print(name, file=log)


def _collect_artifact_pairs(artifact: Path) -> dict[str, set[str]]:
    if artifact.is_symlink() or not artifact.is_dir():
        _fail("Expected an update artifact directory")
    pairs: dict[str, set[str]] = {}
    for path in artifact.iterdir():
        if path.name == "failures.txt" and path.is_file() and not path.is_symlink():
            continue
        if (
            path.is_symlink()
            or not path.is_file()
            or path.suffix not in ARTIFACT_LIMITS
            or not TOOL.fullmatch(path.stem)
        ):
            _fail("Unexpected update artifact entry")
        limit = ARTIFACT_LIMITS[path.suffix]
        if path.stat().st_size > limit:
            _fail(f"Update artifact {path.name} exceeds the {limit:,}-byte transfer limit")
        pairs.setdefault(path.stem, set()).add(path.suffix)
    if any(suffixes != {".toml", ".json"} for suffixes in pairs.values()):
        _fail("Incomplete update artifact")
    return pairs


@app.command()
def main(
    artifact: Annotated[Path, typer.Argument(help="Artifact directory for updates")],
    generate_mise: Annotated[
        str | None, typer.Option("--generate-mise", metavar="TOOL", help="Generate mise updates for TOOL or all")
    ] = None,
) -> None:
    """Validate data from the binary updater and publish catalog-only pull requests."""
    if generate_mise is not None:
        try:
            tools = mise_tools()
        except ValueError as error:
            _fail(str(error))
        if generate_mise not in {"all", *(f"mise-{tool}" for tool in tools)}:
            _fail("Unknown mise update target")
        generate_mise_updates(artifact, generate_mise)
        return
    repo = os.environ["GITHUB_REPOSITORY"]
    base = os.environ["GITHUB_SHA"]
    if not os.environ.get("GH_TOKEN", ""):
        _fail("The publication credential is missing")
    if not OID.fullmatch(base) or command("git", "rev-parse", "HEAD").strip() != base:
        _fail("Publication must use the workflow commit")
    if remote_tip("refs/heads/main") != base:
        _fail("Generation did not use current main")
    pairs = _collect_artifact_pairs(artifact)
    try:
        _load_auto_merge_policy()
    except ValueError as error:
        _fail(f"Invalid auto-merge policy: {error}")
    failed = False
    for name in sorted(pairs):
        try:
            publish(name, artifact, base, repo)
        except ValueError, KeyError, TypeError, OSError, subprocess.CalledProcessError:
            print(f"Publication failed for {name}", file=sys.stderr)
            failed = True
    if failed:
        raise typer.Exit(code=1)


if __name__ == "__main__":
    app()
