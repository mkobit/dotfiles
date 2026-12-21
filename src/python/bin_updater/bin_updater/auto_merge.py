"""Evaluate auto-merge eligibility from a decoupled policy mapping."""

import json
import re
import sys
import tomllib
from collections.abc import Mapping, Sequence
from pathlib import Path, PurePosixPath
from typing import Annotated, Any, Literal

import typer
from packaging.specifiers import SpecifierSet
from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

AutoMergeMode = Literal["off", "dry-run", "on"]
BumpKind = Literal["patch", "minor", "major"]
TargetKind = Literal["bin", "mise", "ai_plugin", "dependabot"]
ReasonCode = Literal["mode-off", "disabled", "version-gate", "files", "files-only", "invalid-input"]

BUMP_ORDER: dict[BumpKind, int] = {"patch": 0, "minor": 1, "major": 2}
SUPPORTED_DEPENDABOT_ECOSYSTEMS = frozenset({"uv", "github_actions", "docker"})
PROTECTED_WORKFLOWS = frozenset(
    {
        "auto-merge.yml",
        "auto-merge.yaml",
        "binary-tool-updates.yml",
        "binary-tool-updates.yaml",
        "verify-lockfile.yml",
        "verify-lockfile.yaml",
        "ci-retry-unallocated.yml",
        "ci-retry-unallocated.yaml",
        "ci.yml",
        "ci.yaml",
    }
)
PROTECTED_ACTIONS = frozenset({"setup-mise", "setup-chezmoi"})
PROTECTED_UV_PACKAGES = frozenset({"bin_updater", "chezmoi_cli"})
DEFAULT_POLICY_FILE = Path("src/chezmoi/.chezmoidata/bin-updates.toml")
MAX_PR_FILES = 100
_TEMURIN_VERSION = re.compile(r"^temurin-(\d+\.\d+\.\d+)\+(\d+)\.0\.LTS$")

app = typer.Typer(help="Evaluate auto-merge policy against update candidates.")


def _validate_allow_specifier(value: str | None) -> str | None:
    if value is None:
        return None
    if value.strip() == "":
        raise ValueError("allow specifier must not be empty or whitespace-only")
    spec = SpecifierSet(value)
    if len(spec) == 0:
        raise ValueError(f"allow specifier must contain at least one constraint: {value!r}")
    return value


def _normalize_ecosystem(ecosystem: str) -> str:
    return ecosystem.strip().lower().replace("-", "_")


def _normalize_package_name(ecosystem: str, name: str) -> str:
    if ecosystem == "uv":
        return canonicalize_name(name)
    if ecosystem == "github_actions":
        return name.strip().lower()
    return name.strip()


class AutoMergeRule(BaseModel):
    """Rule layer controlling auto-merge eligibility and version gates."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    enabled: bool | None = None
    max_bump: BumpKind | None = None
    allow: str | None = None
    allow_prereleases: bool | None = None

    @field_validator("allow")
    @classmethod
    def _validate_allow(cls, value: str | None) -> str | None:
        return _validate_allow_specifier(value)


class DependabotEcosystemPolicy(AutoMergeRule):
    """Ecosystem default rule and exact per-package overrides for Dependabot."""

    packages: dict[str, AutoMergeRule] = Field(default_factory=dict)


class AutoMergeTargets(BaseModel):
    """Per-target default rules for the custom updater."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    bin: AutoMergeRule = Field(default_factory=AutoMergeRule)
    mise: AutoMergeRule = Field(default_factory=AutoMergeRule)
    ai_plugin: AutoMergeRule = Field(default_factory=AutoMergeRule)


class AutoMergePolicy(BaseModel):
    """Top-level auto-merge policy decoupled from its storage backend."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    mode: AutoMergeMode = "dry-run"
    max_bump: BumpKind = "minor"
    allow: str | None = None
    allow_prereleases: bool = False
    targets: AutoMergeTargets = Field(default_factory=AutoMergeTargets)
    tools: dict[str, AutoMergeRule] = Field(default_factory=dict)
    dependabot: dict[str, DependabotEcosystemPolicy] = Field(default_factory=dict)

    @field_validator("allow")
    @classmethod
    def _validate_allow(cls, value: str | None) -> str | None:
        return _validate_allow_specifier(value)

    @model_validator(mode="after")
    def _canonicalize_dependabot(self) -> AutoMergePolicy:
        normalized_ecos: dict[str, DependabotEcosystemPolicy] = {}
        for raw_eco, eco_policy in self.dependabot.items():
            eco = _normalize_ecosystem(raw_eco)
            if eco not in SUPPORTED_DEPENDABOT_ECOSYSTEMS:
                raise ValueError(f"Unsupported dependabot ecosystem in policy: {raw_eco!r}")
            if eco in normalized_ecos:
                raise ValueError(f"Duplicate dependabot ecosystem after normalization: {raw_eco!r}")
            normalized_pkgs: dict[str, AutoMergeRule] = {}
            for raw_pkg, rule in eco_policy.packages.items():
                pkg = _normalize_package_name(eco, raw_pkg)
                if pkg in normalized_pkgs:
                    raise ValueError(f"Duplicate package in dependabot.{eco} after normalization: {raw_pkg!r}")
                normalized_pkgs[pkg] = rule
            normalized_ecos[eco] = DependabotEcosystemPolicy(
                enabled=eco_policy.enabled,
                max_bump=eco_policy.max_bump,
                allow=eco_policy.allow,
                allow_prereleases=eco_policy.allow_prereleases,
                packages=normalized_pkgs,
            )
        object.__setattr__(self, "dependabot", normalized_ecos)
        return self


class UpdateCandidate(BaseModel):
    """Single package or binary version change to evaluate."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    target: TargetKind
    name: str
    old_version: str
    new_version: str
    ecosystem: str | None = None


class AutoMergeDecision(BaseModel):
    """Result of evaluating one update or a grouped PR."""

    model_config = ConfigDict(frozen=True)

    eligible: bool
    reason: str
    mode: AutoMergeMode
    rule_source: str
    reason_code: ReasonCode | None = None

    def format_line(self) -> str:
        status = "eligible" if self.eligible else "blocked"
        # Neutralize control chars, Markdown code fences, and GitHub Actions workflow commands.
        safe_reason = (
            re.sub(r"[\x00-\x1f\x7f]+", " ", self.reason)
            .replace("```", "'''")
            .replace("##[", "# #[")
            .replace("::", ": :")
        )
        return f"Auto-merge [{self.mode}]: {status} - {safe_reason}"


def parse_auto_merge_policy(raw: Mapping[str, Any]) -> AutoMergePolicy:
    """Validate and construct an AutoMergePolicy from a plain mapping."""
    return AutoMergePolicy.model_validate(dict(raw))


def load_auto_merge_policy_from_toml(path: Path = DEFAULT_POLICY_FILE) -> AutoMergePolicy:
    """Read [bin_updates.auto_merge] directly from a TOML file without chezmoi."""
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    section = data.get("bin_updates", {}).get("auto_merge")
    if not isinstance(section, dict):
        raise ValueError(f"Missing [bin_updates.auto_merge] table in {path}")
    return parse_auto_merge_policy(section)


def _parse_version(raw: str) -> Version:
    """Parse SemVer, CalVer (e.g. 2026.12.20), PEP 440, v-prefixed, or Temurin LTS versions.

    Temurin versions (`temurin-21.0.5+11.0.LTS`) map the build number to a fourth
    release segment (`21.0.5.11`), so build-only updates classify as `patch`.
    """
    stripped = raw.strip()
    temurin = _TEMURIN_VERSION.fullmatch(stripped)
    if temurin is not None:
        return Version(f"{temurin.group(1)}.{temurin.group(2)}")
    if len(stripped) >= 2 and stripped[0] in {"v", "V"} and stripped[1] in {"v", "V"}:
        raise ValueError(f"Unsupported version format: {raw!r}")
    try:
        return Version(stripped)
    except InvalidVersion as error:
        raise ValueError(f"Unsupported version format: {raw!r}") from error


def _classify_parsed_bump(old: Version, new: Version) -> BumpKind:
    if new.epoch != old.epoch or new.major != old.major:
        return "major"
    if new.minor != old.minor:
        return "minor"
    return "patch"


def classify_bump(old_version: str, new_version: str) -> BumpKind:
    """Classify a forward version bump as patch, minor, or major.

    PEP 440 epoch changes always classify as `major`. For `0.x` releases,
    `0.10.1 -> 0.11.0` classifies as `minor`; use explicit `allow` bounds
    such as `"<1.0.0"` when gating pre-1.0 tools.
    """
    old = _parse_version(old_version)
    new = _parse_version(new_version)
    if new <= old:
        raise ValueError(f"Expected a forward version bump, got {old_version!r} -> {new_version!r}")
    return _classify_parsed_bump(old, new)


def _merge_rule(base: AutoMergeRule, override: AutoMergeRule) -> AutoMergeRule:
    return AutoMergeRule(
        enabled=base.enabled if override.enabled is None else override.enabled,
        max_bump=base.max_bump if override.max_bump is None else override.max_bump,
        allow=base.allow if override.allow is None else override.allow,
        allow_prereleases=base.allow_prereleases if override.allow_prereleases is None else override.allow_prereleases,
    )


def resolve_rule(policy: AutoMergePolicy, candidate: UpdateCandidate) -> tuple[AutoMergeRule, str]:
    """Resolve the effective rule for a candidate using normalized exact matches only."""
    effective = AutoMergeRule(
        enabled=False,
        max_bump=policy.max_bump,
        allow=policy.allow,
        allow_prereleases=policy.allow_prereleases,
    )
    if candidate.target == "dependabot":
        if candidate.ecosystem is None or candidate.ecosystem == "":
            return effective, "missing-ecosystem"
        eco = _normalize_ecosystem(candidate.ecosystem)
        eco_policy = policy.dependabot.get(eco)
        if eco_policy is None:
            return effective, f"dependabot.{eco}"
        effective = _merge_rule(
            effective,
            AutoMergeRule(
                enabled=eco_policy.enabled,
                max_bump=eco_policy.max_bump,
                allow=eco_policy.allow,
                allow_prereleases=eco_policy.allow_prereleases,
            ),
        )
        source = f"dependabot.{eco}"
        pkg_key = _normalize_package_name(eco, candidate.name)
        if pkg_key in eco_policy.packages:
            effective = _merge_rule(effective, eco_policy.packages[pkg_key])
            source = f"dependabot.{eco}.packages.{pkg_key}"
        return effective, source

    return _resolve_tool_rule(policy, candidate, effective)


def _tool_matches_target(target: TargetKind, name: str) -> bool:
    if target == "mise":
        return name.startswith("mise-")
    if target == "ai_plugin":
        return name.startswith("ai-plugin-")
    return not name.startswith(("mise-", "ai-plugin-"))


def _resolve_tool_rule(
    policy: AutoMergePolicy, candidate: UpdateCandidate, effective: AutoMergeRule
) -> tuple[AutoMergeRule, str]:
    target_rule = getattr(policy.targets, candidate.target)
    merged = _merge_rule(effective, target_rule)
    source = f"targets.{candidate.target}"
    # Prevent bare catalog tool overrides (e.g. tools.fzf) from matching mise/ai_plugin targets.
    if _tool_matches_target(candidate.target, candidate.name) and candidate.name in policy.tools:
        return _merge_rule(merged, policy.tools[candidate.name]), f"tools.{candidate.name}"
    return merged, source


def _evaluate_version_gate(rule: AutoMergeRule, candidate: UpdateCandidate, source: str) -> tuple[BumpKind | None, str]:
    try:
        old_parsed = _parse_version(candidate.old_version)
        new_parsed = _parse_version(candidate.new_version)
    except ValueError as error:
        return None, str(error)

    allow_prereleases = rule.allow_prereleases is True
    max_bump: BumpKind = rule.max_bump or "minor"
    bump = _classify_parsed_bump(old_parsed, new_parsed)
    failure = ""
    if old_parsed.local is not None or new_parsed.local is not None:
        failure = f"Local versions are not allowed for {candidate.name} ({source})"
    elif new_parsed <= old_parsed:
        failure = f"Expected a forward version bump, got {candidate.old_version!r} -> {candidate.new_version!r}"
    elif not allow_prereleases and (
        new_parsed.is_prerelease or new_parsed.is_devrelease or new_parsed.is_postrelease
    ):
        failure = f"{candidate.name} {candidate.new_version} is a prerelease, dev, or post release ({source})"
    elif rule.allow is not None and not SpecifierSet(rule.allow).contains(new_parsed, prereleases=allow_prereleases):
        failure = f"{candidate.name} {candidate.new_version} does not match allow {rule.allow!r} ({source})"
    elif BUMP_ORDER[bump] > BUMP_ORDER[max_bump]:
        failure = f"{candidate.name} {bump} bump exceeds max_bump {max_bump!r} ({source})"
    return (None, failure) if failure else (bump, "")


def evaluate_update(policy: AutoMergePolicy, candidate: UpdateCandidate) -> AutoMergeDecision:
    """Evaluate a single update candidate against the auto-merge policy."""
    if policy.mode == "off":
        return AutoMergeDecision(
            eligible=False,
            reason="auto-merge mode is off",
            mode=policy.mode,
            rule_source="mode",
            reason_code="mode-off",
        )

    rule, source = resolve_rule(policy, candidate)
    if rule.enabled is not True:
        return AutoMergeDecision(
            eligible=False,
            reason=f"disabled by {source}",
            mode=policy.mode,
            rule_source=source,
            reason_code="disabled",
        )

    bump, failure = _evaluate_version_gate(rule, candidate, source)
    if bump is None:
        return AutoMergeDecision(
            eligible=False,
            reason=failure,
            mode=policy.mode,
            rule_source=source,
            reason_code="version-gate",
        )

    return AutoMergeDecision(
        eligible=True,
        reason=f"{candidate.name} {candidate.old_version} -> {candidate.new_version} ({bump}) allowed by {source}",
        mode=policy.mode,
        rule_source=source,
    )


def evaluate_group(policy: AutoMergePolicy, candidates: Sequence[UpdateCandidate]) -> AutoMergeDecision:
    """Evaluate a grouped update PR. Every candidate must pass."""
    if not candidates:
        return AutoMergeDecision(
            eligible=False,
            reason="no update candidates provided",
            mode=policy.mode,
            rule_source="empty",
            reason_code="invalid-input",
        )
    decisions = [evaluate_update(policy, candidate) for candidate in candidates]
    for decision in decisions:
        if not decision.eligible:
            return decision
    return AutoMergeDecision(
        eligible=True,
        reason=f"all {len(decisions)} update(s) eligible",
        mode=policy.mode,
        rule_source=",".join(dict.fromkeys(d.rule_source for d in decisions)),
    )


def _is_safe_relpath(raw: str) -> PurePosixPath | None:
    if raw == "" or raw.startswith("/") or "\\" in raw or any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in raw):
        return None
    path = PurePosixPath(raw)
    if not path.parts or path.is_absolute() or ".." in path.parts or "." in path.parts or str(path) != raw:
        return None
    return path


def _is_allowed_uv_path(path: PurePosixPath) -> bool:
    parts = path.parts
    if parts in {("uv.lock",), ("pyproject.toml",)}:
        return True
    return (
        len(parts) == 4
        and parts[:2] == ("src", "python")
        and parts[2] not in PROTECTED_UV_PACKAGES
        and parts[3] == "pyproject.toml"
    )


def _is_allowed_github_actions_path(path: PurePosixPath) -> bool:
    parts = path.parts
    if len(parts) == 3 and parts[:2] == (".github", "workflows"):
        return path.suffix in {".yml", ".yaml"} and path.name not in PROTECTED_WORKFLOWS
    if len(parts) == 4 and parts[:2] == (".github", "actions"):
        return parts[2] not in PROTECTED_ACTIONS and path.name in {"action.yml", "action.yaml"}
    return False


def _is_allowed_docker_path(path: PurePosixPath) -> bool:
    parts = path.parts
    if len(parts) != 5 or parts[:4] != ("src", "openshell", "images", "shared"):
        return False
    return path.name == "Dockerfile" or path.name.startswith("Dockerfile.")


def _allowed_dependabot_files(files: Sequence[str], ecosystem: str | None) -> tuple[bool, str]:
    if ecosystem is None or ecosystem == "":
        return False, "missing dependabot ecosystem"
    eco = _normalize_ecosystem(ecosystem)
    safe_paths: list[PurePosixPath] = []
    for raw in files:
        parsed = _is_safe_relpath(raw)
        if parsed is None:
            return False, f"unsafe file path: {raw!r}"
        safe_paths.append(parsed)
    if eco == "uv":
        bad = [str(p) for p in safe_paths if not _is_allowed_uv_path(p)]
        return (False, f"unexpected files for uv: {bad}") if bad else (True, "uv allowlist matched")
    if eco == "github_actions":
        bad = [str(p) for p in safe_paths if not _is_allowed_github_actions_path(p)]
        return (
            (False, f"unexpected files for github-actions: {bad}")
            if bad
            else (True, "github-actions allowlist matched")
        )
    if eco == "docker":
        bad = [str(p) for p in safe_paths if not _is_allowed_docker_path(p)]
        return (False, f"unexpected files for docker: {bad}") if bad else (True, "docker allowlist matched")
    return False, f"unknown dependabot ecosystem: {ecosystem}"


def _allowed_catalog_files(files: Sequence[str], target: TargetKind, expected_catalog: str | None) -> tuple[bool, str]:
    if expected_catalog is None:
        return False, "missing expected catalog path"
    safe_expected = _is_safe_relpath(expected_catalog)
    if safe_expected is None:
        return False, f"unsafe expected catalog path: {expected_catalog!r}"
    safe_files = [_is_safe_relpath(raw) for raw in files]
    if any(p is None for p in safe_files) or safe_files != [safe_expected]:
        return False, f"unexpected files for {target}: {list(files)}"
    return True, "catalog allowlist matched"


def is_allowed_files(
    files: Sequence[str],
    target: TargetKind,
    *,
    ecosystem: str | None = None,
    expected_catalog: str | None = None,
) -> tuple[bool, str]:
    """Verify changed PR files match the strict allowlist for the update target."""
    if not files:
        return False, "no changed files reported"
    if len(files) >= MAX_PR_FILES:
        return False, f"changed file list reached limit ({MAX_PR_FILES}); failing closed"
    if target in {"bin", "mise", "ai_plugin"}:
        return _allowed_catalog_files(files, target, expected_catalog)
    return _allowed_dependabot_files(files, ecosystem)


def _extract_file_paths(raw_files: object) -> list[str]:
    if not isinstance(raw_files, list):
        raise ValueError("changed files input must be a JSON array")
    paths: list[str] = []
    for entry in raw_files:
        if isinstance(entry, str):
            paths.append(entry)
        elif isinstance(entry, dict) and isinstance(entry.get("filename"), str):
            paths.append(entry["filename"])
            previous = entry.get("previous_filename")
            if previous is not None:
                if not isinstance(previous, str):
                    raise ValueError("previous_filename must be a string or null")
                if previous != "":
                    paths.append(previous)
        else:
            raise ValueError("changed files entries must be strings or GitHub PR file objects")
    return paths


def _load_files_input(files_json: str | None, files_file: Path | None) -> list[str]:
    if files_json is not None and files_file is not None:
        raise ValueError("specify either --files-json or --files-file, not both")
    raw_text = files_file.read_text(encoding="utf-8") if files_file is not None else files_json
    if raw_text is None:
        raise ValueError("missing changed files input")
    return _extract_file_paths(json.loads(raw_text))


def _check_batch_consistency(
    candidates: Sequence[UpdateCandidate],
    ecosystem: str | None,
) -> tuple[TargetKind | None, str]:
    targets = {c.target for c in candidates}
    if len(targets) != 1:
        return None, f"mixed targets in update batch: {sorted(targets)}"
    target = next(iter(targets))
    if target == "dependabot":
        if ecosystem is None or ecosystem == "":
            return None, "missing --ecosystem for dependabot batch"
        expected_eco = _normalize_ecosystem(ecosystem)
        bad = [
            c.ecosystem for c in candidates if c.ecosystem is None or _normalize_ecosystem(c.ecosystem) != expected_eco
        ]
        if bad:
            return None, f"candidate ecosystems do not match --ecosystem {ecosystem!r}: {bad}"
    return target, ""


def _invalid_input(policy: AutoMergePolicy, reason: str, rule_source: str = "input") -> AutoMergeDecision:
    return AutoMergeDecision(
        eligible=False,
        reason=reason,
        mode=policy.mode,
        rule_source=rule_source,
        reason_code="invalid-input",
    )


def _validate_cli_files(
    policy: AutoMergePolicy,
    candidates: Sequence[UpdateCandidate],
    files_json: str | None,
    files_file: Path | None,
    ecosystem: str | None,
    expected_catalog: str | None,
) -> AutoMergeDecision | None:
    if files_json is None and files_file is None:
        return _invalid_input(policy, "changed files input (--files-json or --files-file) is required", "files")
    target, consistency_error = _check_batch_consistency(candidates, ecosystem)
    if target is None:
        return _invalid_input(policy, consistency_error, "batch")
    try:
        files = _load_files_input(files_json, files_file)
    except (OSError, json.JSONDecodeError, ValueError) as error:
        return _invalid_input(policy, f"invalid changed files input: {error}", "files")
    allowed, file_reason = is_allowed_files(files, target, ecosystem=ecosystem, expected_catalog=expected_catalog)
    if not allowed:
        return AutoMergeDecision(
            eligible=False,
            reason=file_reason,
            mode=policy.mode,
            rule_source="files",
            reason_code="files",
        )
    return None


def _evaluate_cli(
    policy: AutoMergePolicy,
    raw_input: str,
    files_json: str | None,
    files_file: Path | None,
    ecosystem: str | None,
    expected_catalog: str | None,
) -> AutoMergeDecision:
    if policy.mode == "off":
        return AutoMergeDecision(
            eligible=False,
            reason="auto-merge mode is off",
            mode=policy.mode,
            rule_source="mode",
            reason_code="mode-off",
        )
    if not raw_input:
        return _invalid_input(policy, "no update candidates provided on stdin", "stdin")
    try:
        payload = json.loads(raw_input)
        items = payload if isinstance(payload, list) else [payload]
        candidates = [UpdateCandidate.model_validate(item) for item in items]
    except (json.JSONDecodeError, ValidationError, ValueError) as error:
        return _invalid_input(policy, f"invalid candidate input: {error}", "stdin")
    if not candidates:
        return _invalid_input(policy, "no update candidates provided", "empty")
    file_failure = _validate_cli_files(policy, candidates, files_json, files_file, ecosystem, expected_catalog)
    if file_failure is not None:
        return file_failure
    return evaluate_group(policy, candidates)


def _evaluate_files_only(
    policy: AutoMergePolicy,
    files_json: str | None,
    files_file: Path | None,
    ecosystem: str | None,
    expected_catalog: str | None,
) -> AutoMergeDecision:
    if policy.mode == "off":
        return AutoMergeDecision(
            eligible=False,
            reason="auto-merge mode is off",
            mode=policy.mode,
            rule_source="mode",
            reason_code="mode-off",
        )
    try:
        files = _load_files_input(files_json, files_file)
    except (OSError, json.JSONDecodeError, ValueError) as error:
        return _invalid_input(policy, f"invalid changed files input: {error}", "files")
    target: TargetKind = "dependabot" if ecosystem is not None else "bin"
    allowed, file_reason = is_allowed_files(
        files,
        target,
        ecosystem=ecosystem,
        expected_catalog=expected_catalog,
    )
    if not allowed:
        return AutoMergeDecision(
            eligible=False,
            reason=file_reason,
            mode=policy.mode,
            rule_source="files",
            reason_code="files",
        )
    # Files-only checks never return eligible=True because rule and version gates were not evaluated.
    return AutoMergeDecision(
        eligible=False,
        reason=f"{file_reason} (rule and version gates not evaluated)",
        mode=policy.mode,
        rule_source="files",
        reason_code="files-only",
    )


@app.command()
def main(
    policy_file: Annotated[
        Path, typer.Option("--policy-file", help="Path to TOML file with [bin_updates.auto_merge].")
    ] = DEFAULT_POLICY_FILE,
    files_json: Annotated[
        str | None, typer.Option("--files-json", help="JSON array of file paths or GitHub PR file objects.")
    ] = None,
    files_file: Annotated[
        Path | None, typer.Option("--files-file", help="Path to a JSON file containing changed PR file entries.")
    ] = None,
    ecosystem: Annotated[
        str | None, typer.Option("--ecosystem", help="Dependabot ecosystem for file allowlist checks.")
    ] = None,
    expected_catalog: Annotated[
        str | None, typer.Option("--expected-catalog", help="Expected single catalog path for bin/mise/ai_plugin.")
    ] = None,
    check_files_only: Annotated[
        bool, typer.Option("--check-files-only", help="Validate changed files only without marking eligible.")
    ] = False,
    output_json: Annotated[bool, typer.Option("--json", help="Emit decision as JSON.")] = False,
) -> None:
    """Evaluate update candidates from stdin or validate changed files only."""
    policy = load_auto_merge_policy_from_toml(policy_file)
    if check_files_only:
        decision = _evaluate_files_only(policy, files_json, files_file, ecosystem, expected_catalog)
    else:
        decision = _evaluate_cli(policy, sys.stdin.read().strip(), files_json, files_file, ecosystem, expected_catalog)

    if output_json:
        typer.echo(decision.model_dump_json())
    else:
        typer.echo(decision.format_line())


if __name__ == "__main__":
    app()
