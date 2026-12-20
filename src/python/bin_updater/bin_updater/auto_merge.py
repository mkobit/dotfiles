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
from packaging.version import InvalidVersion, Version
from pydantic import BaseModel, ConfigDict, Field, field_validator

AutoMergeMode = Literal["off", "dry-run", "on"]
BumpKind = Literal["patch", "minor", "major"]
TargetKind = Literal["bin", "mise", "ai_plugin", "dependabot"]
ReasonCode = Literal["mode-off", "disabled", "version-gate", "files", "invalid-input"]

BUMP_ORDER: dict[BumpKind, int] = {"patch": 0, "minor": 1, "major": 2}
DEFAULT_POLICY_FILE = Path("src/chezmoi/.chezmoidata/bin-updates.toml")
MAX_PR_FILES = 3000
_TEMURIN_VERSION = re.compile(r"^temurin-(\d+\.\d+\.\d+)\+(\d+)\.0\.LTS$")

app = typer.Typer(help="Evaluate auto-merge policy against update candidates.")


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
        if value is not None:
            SpecifierSet(value)
        return value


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
        if value is not None:
            SpecifierSet(value)
        return value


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
        return f"Auto-merge [{self.mode}]: {status} - {self.reason}"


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


def _normalize_ecosystem(ecosystem: str) -> str:
    return ecosystem.replace("-", "_")


def _parse_version(raw: str) -> Version:
    """Parse SemVer, CalVer (e.g. 2026.12.20), PEP 440, v-prefixed, or Temurin LTS versions.

    Temurin versions (`temurin-21.0.5+11.0.LTS`) map the build number to a fourth
    release segment (`21.0.5.11`), so build-only updates classify as `patch`.
    """
    stripped = raw.strip()
    temurin = _TEMURIN_VERSION.fullmatch(stripped)
    if temurin is not None:
        return Version(f"{temurin.group(1)}.{temurin.group(2)}")
    cleaned = stripped.removeprefix("v")
    try:
        return Version(cleaned)
    except InvalidVersion as error:
        raise ValueError(f"Unsupported version format: {raw!r}") from error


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
    if new.epoch != old.epoch or new.major != old.major:
        return "major"
    if new.minor != old.minor:
        return "minor"
    return "patch"


def _merge_rule(base: AutoMergeRule, override: AutoMergeRule) -> AutoMergeRule:
    return AutoMergeRule(
        enabled=base.enabled if override.enabled is None else override.enabled,
        max_bump=base.max_bump if override.max_bump is None else override.max_bump,
        allow=base.allow if override.allow is None else override.allow,
        allow_prereleases=base.allow_prereleases if override.allow_prereleases is None else override.allow_prereleases,
    )


def resolve_rule(policy: AutoMergePolicy, candidate: UpdateCandidate) -> tuple[AutoMergeRule, str]:
    """Resolve the effective rule for a candidate using exact matches only."""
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
        if candidate.name in eco_policy.packages:
            effective = _merge_rule(effective, eco_policy.packages[candidate.name])
            source = f"dependabot.{eco}.packages.{candidate.name}"
        return effective, source

    target_rule = getattr(policy.targets, candidate.target)
    effective = _merge_rule(effective, target_rule)
    source = f"targets.{candidate.target}"
    if candidate.name in policy.tools:
        effective = _merge_rule(effective, policy.tools[candidate.name])
        source = f"tools.{candidate.name}"
    return effective, source


def _evaluate_version_gate(rule: AutoMergeRule, candidate: UpdateCandidate, source: str) -> tuple[BumpKind | None, str]:
    try:
        old_parsed = _parse_version(candidate.old_version)
        new_parsed = _parse_version(candidate.new_version)
    except ValueError as error:
        return None, str(error)

    if new_parsed <= old_parsed:
        return None, f"Expected a forward version bump, got {candidate.old_version!r} -> {candidate.new_version!r}"

    allow_prereleases = rule.allow_prereleases is True
    if not allow_prereleases and (new_parsed.is_prerelease or new_parsed.is_devrelease):
        return None, f"{candidate.name} {candidate.new_version} is a prerelease or dev release ({source})"

    if new_parsed.epoch != old_parsed.epoch or new_parsed.major != old_parsed.major:
        bump: BumpKind = "major"
    elif new_parsed.minor != old_parsed.minor:
        bump = "minor"
    else:
        bump = "patch"

    if rule.allow is not None:
        spec = SpecifierSet(rule.allow)
        if not spec.contains(new_parsed, prereleases=allow_prereleases):
            return None, f"{candidate.name} {candidate.new_version} does not match allow {rule.allow!r} ({source})"

    max_bump: BumpKind = rule.max_bump or "minor"
    if BUMP_ORDER[bump] > BUMP_ORDER[max_bump]:
        return None, f"{candidate.name} {bump} bump exceeds max_bump {max_bump!r} ({source})"
    return bump, ""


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
    if raw == "" or raw.startswith("/") or "\\" in raw:
        return None
    path = PurePosixPath(raw)
    if path.is_absolute() or ".." in path.parts or "." in path.parts:
        return None
    return path


def _is_allowed_github_actions_path(path: PurePosixPath) -> bool:
    parts = path.parts
    if parts == (".github", "workflows", "actions.lock"):
        return True
    if len(parts) == 3 and parts[:2] == (".github", "workflows"):
        return path.suffix in {".yml", ".yaml"}
    if len(parts) == 4 and parts[:2] == (".github", "actions"):
        return path.name in {"action.yml", "action.yaml"}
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
        bad = [str(p) for p in safe_paths if p.parts not in {("uv.lock",), ("pyproject.toml",)}]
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
        return False, f"changed file list reached GitHub cap ({MAX_PR_FILES}); failing closed"
    if target in {"bin", "mise", "ai_plugin"}:
        if expected_catalog is None:
            return False, "missing expected catalog path"
        if list(files) != [expected_catalog]:
            return False, f"unexpected files for {target}: {list(files)}"
        return True, "catalog allowlist matched"
    return _allowed_dependabot_files(files, ecosystem)


def _extract_file_paths(raw_files: object) -> list[str]:
    if not isinstance(raw_files, list):
        raise ValueError("--files-json must be a JSON array")
    paths: list[str] = []
    for entry in raw_files:
        if isinstance(entry, str):
            paths.append(entry)
        elif isinstance(entry, dict) and isinstance(entry.get("filename"), str):
            paths.append(entry["filename"])
            previous = entry.get("previous_filename")
            if isinstance(previous, str) and previous != "":
                paths.append(previous)
        else:
            raise ValueError("--files-json entries must be strings or GitHub PR file objects")
    return paths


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


def _evaluate_cli(
    policy: AutoMergePolicy,
    raw_input: str,
    files_json: str | None,
    ecosystem: str | None,
    expected_catalog: str | None,
) -> AutoMergeDecision:
    if not raw_input:
        return AutoMergeDecision(
            eligible=False,
            reason="no update candidates provided on stdin",
            mode=policy.mode,
            rule_source="stdin",
            reason_code="invalid-input",
        )
    payload = json.loads(raw_input)
    items = payload if isinstance(payload, list) else [payload]
    candidates = [UpdateCandidate.model_validate(item) for item in items]
    if files_json is not None:
        target, consistency_error = _check_batch_consistency(candidates, ecosystem)
        if target is None:
            return AutoMergeDecision(
                eligible=False,
                reason=consistency_error,
                mode=policy.mode,
                rule_source="batch",
                reason_code="invalid-input",
            )
        files = _extract_file_paths(json.loads(files_json))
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
    return evaluate_group(policy, candidates)


@app.command()
def main(
    policy_file: Annotated[
        Path, typer.Option("--policy-file", help="Path to TOML file with [bin_updates.auto_merge].")
    ] = DEFAULT_POLICY_FILE,
    files_json: Annotated[
        str | None, typer.Option("--files-json", help="JSON array of file paths or GitHub PR file objects.")
    ] = None,
    ecosystem: Annotated[
        str | None, typer.Option("--ecosystem", help="Dependabot ecosystem for file allowlist checks.")
    ] = None,
    expected_catalog: Annotated[
        str | None, typer.Option("--expected-catalog", help="Expected single catalog path for bin/mise/ai_plugin.")
    ] = None,
    check_files_only: Annotated[
        bool, typer.Option("--check-files-only", help="Validate --files-json without parsing PR body candidates.")
    ] = False,
    output_json: Annotated[bool, typer.Option("--json", help="Emit decision as JSON.")] = False,
) -> None:
    """Evaluate update candidates from stdin or validate changed files only."""
    policy = load_auto_merge_policy_from_toml(policy_file)
    if check_files_only:
        if files_json is None:
            raise typer.BadParameter("--files-json is required with --check-files-only")
        files = _extract_file_paths(json.loads(files_json))
        target: TargetKind = "dependabot" if ecosystem is not None else "bin"
        allowed, file_reason = is_allowed_files(
            files,
            target,
            ecosystem=ecosystem,
            expected_catalog=expected_catalog,
        )
        decision = AutoMergeDecision(
            eligible=allowed,
            reason=file_reason if not allowed else f"{file_reason} (version evaluation pending structured metadata)",
            mode=policy.mode,
            rule_source="files",
            reason_code=None if allowed else "files",
        )
    else:
        decision = _evaluate_cli(policy, sys.stdin.read().strip(), files_json, ecosystem, expected_catalog)

    if output_json:
        typer.echo(decision.model_dump_json())
    else:
        typer.echo(decision.format_line())


if __name__ == "__main__":
    app()
