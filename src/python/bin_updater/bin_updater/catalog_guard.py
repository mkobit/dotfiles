"""Validate catalog updates using Git objects and the standard library."""

import argparse
import re
import subprocess
import tomllib
from dataclasses import dataclass
from typing import Any

DATA = "src/chezmoi/.chezmoidata"
CATALOG_PATH = re.compile(rf"{re.escape(DATA)}/(bin|ai/plugins)/([a-z0-9][a-z0-9_-]*)\.toml")
SHA256 = re.compile(r"[a-fA-F0-9]{64}")
COMMIT = re.compile(r"[a-f0-9]{40}")
TRIPLET = r"[0-9]{1,9}\.[0-9]{1,9}\.[0-9]{1,9}"
VERSION_PATTERNS = {"mise": r"v20[0-9]{2}\.[0-9]{1,2}\.[0-9]{1,9}", "zellij": rf"v{TRIPLET}"}
ASSIGNMENT = r'(?m)^(\s*(?:{keys})[ \t]*=[ \t]*)"[^"\r\n]*"(?=[ \t]*(?:#|$))'


@dataclass
class Catalog:
    name: str
    plugin: bool
    document: dict[str, Any]
    entry: dict[str, Any]
    metadata: dict[str, Any]
    download: dict[str, Any]

    @property
    def companions(self) -> dict[str, dict[str, Any]]:
        return {} if self.plugin else companion_groups(self.entry)

    @property
    def version_pattern(self) -> str:
        return VERSION_PATTERNS.get(self.name, TRIPLET) if not self.plugin else TRIPLET

    @property
    def tag_format(self) -> str:
        return self.metadata.get("tag_format", "v{version}")

    @property
    def extract_version(self) -> str:
        prefix, suffix = self.tag_format.split("{version}")
        return f"^{re.escape(prefix)}(?<version>{self.version_pattern}){re.escape(suffix)}$"


def companion_groups(entry: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Return the tables that pin more release downloads to the same version as their tool."""
    return {key: value for key, value in entry.items() if isinstance(value, dict) and "releases" in value}


def parse_catalog(path: str, content: str) -> Catalog:
    match = CATALOG_PATH.fullmatch(path)
    if match is None:
        raise ValueError(f"Unsupported catalog path: {path}")
    kind, name = match.groups()
    data = tomllib.loads(content)
    plugin = kind == "ai/plugins"
    entries = data["ai"]["plugins"] if plugin else data["bin"]
    if set(entries) != {name}:
        raise ValueError(f"Expected one managed version in {path}")
    entry = entries[name]
    # The tool and each companion group pin one version. No other version is permitted.
    groups = 0 if plugin else len(companion_groups(entry))
    if len(re.findall(r"(?m)^\s*version\s*=", content)) != 1 + groups:
        raise ValueError(f"Expected one managed version for each pin group in {path}")
    if plugin:
        return Catalog(name, plugin, data, entry, entry, entry)
    if name == "claude":
        return Catalog(name, plugin, data, entry, entry["updater"], entry["direct_release"])
    download = entry["direct_release"] if name == "chafa" else entry["github_releases"]
    return Catalog(name, plugin, data, entry, download, download)


def annotation(catalog: Catalog) -> str:
    return f"# renovate: datasource=github-releases depName={catalog.metadata['repo']} extractVersion={catalog.extract_version}"


def validate_annotation(path: str, content: str) -> None:
    annotations = [line for line in content.splitlines() if line.lstrip().startswith("# renovate:")]
    if path in {f"{DATA}/bin/chafa.toml", f"{DATA}/bin/openshell.toml"}:
        if annotations:
            raise ValueError(f"Unexpected annotation in unsupported catalog: {path}")
        return
    catalog = parse_catalog(path, content)
    if annotations != [annotation(catalog)] or not re.fullmatch(catalog.version_pattern, catalog.entry["version"]):
        raise ValueError(f"Annotation or version mismatch in {path}")
    if not re.search(r"(?m)^" + re.escape(annotations[0]) + r'\nversion = "[^"\r\n]+"$', content):
        raise ValueError(f"Annotation must immediately precede the version in {path}")


def validate_update(path: str, before: str, after: str, *, version_only: bool = False) -> str:
    baseline = parse_catalog(path, before)
    candidate = parse_catalog(path, after)
    version = candidate.entry["version"]
    if not isinstance(version, str) or not re.fullmatch(baseline.version_pattern, version):
        raise ValueError(f"Invalid version in {path}")
    if version == baseline.entry["version"]:
        raise ValueError(f"Version must change in {path}")
    if version_only and baseline.companions:
        raise ValueError(f"Version-only updates do not support companion releases in {path}")
    _validate_companions(path, baseline, candidate, version)

    keys = ["version"]
    if not version_only:
        keys.extend(_validate_pin(path, baseline, candidate))
    # Compare the source as well as the parsed data so comments and formatting stay intact.
    pattern = ASSIGNMENT.format(keys="|".join(map(re.escape, keys)))
    if re.sub(pattern, r'\1""', before) != re.sub(pattern, r'\1""', after):
        raise ValueError(f"Unexpected source edits in {path}")
    # Restore just the allowed values in the parsed candidate before comparing metadata.
    candidate.entry["version"] = baseline.entry["version"]
    if not version_only:
        if baseline.plugin:
            for key in ("ref", "sha256"):
                candidate.entry[key] = baseline.entry[key]
        else:
            candidate.download["checksums"] = baseline.download["checksums"]
            for group, companion in baseline.companions.items():
                candidate.companions[group]["version"] = companion["version"]
                for release, download in companion["releases"].items():
                    candidate.companions[group]["releases"][release]["checksums"] = download["checksums"]
    if baseline.document != candidate.document:
        raise ValueError(f"Unexpected metadata edits in {path}")
    return version


def _validate_pin(path: str, baseline: Catalog, candidate: Catalog) -> list[str]:
    if baseline.plugin:
        for key, pattern in (("ref", COMMIT), ("sha256", SHA256)):
            value = candidate.entry[key]
            if not isinstance(value, str) or not pattern.fullmatch(value) or value == baseline.entry[key]:
                raise ValueError(f"Invalid or unchanged {key} in {path}")
        return ["ref", "sha256"]
    keys = _validate_checksums(path, baseline.download, candidate.download)
    for group, companion in baseline.companions.items():
        for release, download in companion["releases"].items():
            keys += _validate_checksums(path, download, candidate.companions[group]["releases"][release])
    return keys


def _validate_companions(path: str, baseline: Catalog, candidate: Catalog, version: str) -> None:
    if set(candidate.companions) != set(baseline.companions):
        raise ValueError(f"Companion groups differ from the trusted catalog in {path}")
    for group, companion in baseline.companions.items():
        if candidate.companions[group].get("version") != version:
            raise ValueError(f"Companion version differs from the tool version in {path}")
        if set(candidate.companions[group]["releases"]) != set(companion["releases"]):
            raise ValueError(f"Companion releases differ from the trusted catalog in {path}")


def _validate_checksums(path: str, baseline: dict[str, Any], candidate: dict[str, Any]) -> list[str]:
    platforms = baseline["platforms"]
    checksums = candidate["checksums"]
    if not platforms or set(checksums) != set(platforms):
        raise ValueError(f"Checksum platforms differ from the trusted catalog in {path}")
    if not all(isinstance(sha, str) and SHA256.fullmatch(sha) for sha in checksums.values()):
        raise ValueError(f"Invalid SHA-256 in {path}")
    if all(checksums[key].lower() == baseline["checksums"][key].lower() for key in platforms):
        raise ValueError(f"All checksums are unchanged in {path}")
    return list(platforms)


def git(*args: str) -> str:
    return subprocess.check_output(["git", "--no-replace-objects", *args]).decode("utf-8")


def read_blob(commit: str, path: str) -> str:
    if not COMMIT.fullmatch(commit):
        raise ValueError("Expected a full trusted commit ID")
    entry = git("ls-tree", "--full-tree", commit, "--", path).split("\t", 1)[0]
    if not entry.startswith("100644 blob "):
        raise ValueError(f"Expected a regular Git blob: {path}")
    return git("show", f"{commit}:{path}")


def validate_diff(base: str, head: str) -> None:
    if not COMMIT.fullmatch(base) or not COMMIT.fullmatch(head):
        raise ValueError("Expected full commit IDs")
    paths = git("diff", "--no-renames", "--name-only", "-z", base, head, "--", f"{DATA}/bin", f"{DATA}/ai/plugins")
    for path in paths.split("\0"):
        if path:
            validate_update(path, read_blob(base, path), read_blob(head, path))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pr-head", required=True)
    args = parser.parse_args()
    # The event base can lag behind the main commit in GitHub's test merge.
    parents = git("rev-list", "--parents", "-n", "1", "HEAD").split()
    if len(parents) != 3 or parents[2] != args.pr_head:
        parser.error("Expected a test merge with the PR head as its second parent")
    merge, base, _ = parents
    validate_diff(base, merge)


if __name__ == "__main__":
    main()
