# Self-hosted Renovate for automated dependency, binary, and plugin upgrades

* **Author:** Mike Kobit
* **Status:** Draft (egm-lite)
* **Date:** 2026-12-20
* **Prior exploration:** Closed [PR #1408](https://github.com/mkobit/dotfiles/pull/1408) (`Add dry-run auto-merge policy and evaluator`)

--------------------------------------------------------------------------------

## Overview

This document captures the decision to replace custom auto-merge orchestration (explored in [PR #1408](https://github.com/mkobit/dotfiles/pull/1408)) with a single **self-hosted Renovate** GitHub Actions workflow.
Renovate owns scheduling, cooldowns, grouping, per-target and per-package policies, version gates, PR creation, and enabling GitHub native auto-merge on green CI.
Existing `bin_updater` code stays scoped strictly to content-addressing via Renovate `postUpgradeTasks`: 4-platform binary SHA-256 checksums, Claude's vendor manifest, and AI plugin `codeload.github.com` tarball hashes.

## The problem

The repository currently runs two separate upgrade mechanisms:

1. **Dependabot** (`.github/dependabot.yml`) for `uv`, `github-actions`, and `docker`.
2. **Custom `bin-updater` workflow** (`.github/workflows/binary-tool-updates.yml` + `src/python/bin_updater/`) for 27 binary catalogs (`src/chezmoi/.chezmoidata/bin/*.toml`), `mise` global tools (`src/chezmoi/.chezmoidata/bin/mise.toml`), and AI plugin pins (`src/chezmoi/.chezmoidata/ai/plugins/*.toml`).

We want to auto-merge safe upgrades only when CI is green, with per-target and per-package rules and version gates (for example, auto-PR allowed for a major version bump while auto-merge stays blocked below `1.0.0`).

### Lessons from PR #1408

In [PR #1408](https://github.com/mkobit/dotfiles/pull/1408), we prototyped a decoupled policy evaluator (`auto_merge.py`), a `[bin_updates.auto_merge]` table in `bin-updates.toml`, and a read-only `pull_request_target` dry-run workflow.
Three independent security reviews (`egm-design` + `egm-zoom-out`, isolated Gemini Neon, and Codex `gpt-6.3-astra`) found that the real complexity is **not** version comparison — it is building a safe merge orchestrator around Dependabot:

* **Trusted diff derivation:** Never trust PR bodies or caller-supplied candidate JSON. Every candidate must be derived from trusted `base` and `head` contents, including lockfile transitive changes.
* **Provenance and race conditions:** `pull_request.user.login` only checks the PR opener, not who pushed later commits. Eagerly enabling auto-merge risks merging an ineligible commit on `synchronize` unless checks verify GitHub-verified commit provenance, bind evaluation to both `base` and `head` SHAs, and pass `expectedHeadOid` at merge time.
* **Trust-boundary allowlists:** Auto-merge allowlists must exclude privileged workflows (`auto-merge.yml`, `binary-tool-updates.yml`, `verify-lockfile.yml`, `ci-retry-unallocated.yml`, `ci.yml`), composite actions read by privileged jobs (`setup-mise`, `setup-chezmoi`), shared `actions.lock` without per-entry validation, and evaluator package manifests (`src/python/bin_updater/pyproject.toml`, `src/python/chezmoi_cli/pyproject.toml`).
* **Input and version-gate edge cases:** Canonical path validation (reject control chars, `./`, trailing `/`, `..`, symlinks, and unexpected `previous_filename`), PEP 503 and case-insensitive package normalization, rejecting empty `allow` specifiers (including `allow = ","`), rejecting prereleases/dev/local/post releases by default, separating `mode = "dry-run"` from merge authorization, and neutralizing Markdown fences and legacy `##[` runner commands in logs.
* **GitHub permissions:** Adding/removing existing labels uses `pull-requests: write`; creating labels requires `issues: write`. Do not grant write permissions to a `pull_request_target` workflow that parses untrusted PR data.
* **Repository-fit details discovered:**
  * `uv` is managed by `mise` (`.mise/config.toml` and `src/chezmoi/.chezmoidata/bin/mise.toml`), not in `uv.lock`. `ruff` and `ty` are in the `astral` Dependabot group.
  * `src/openshell/images/shared/Dockerfile` pins `debian:bookworm-slim@sha256:...` and `.github/dependabot.yml` currently has no `cooldown` for `docker`.
  * `gh api --paginate --slurp` and `--jq` are mutually exclusive in GitHub CLI.

Maintaining all of that custom orchestration duplicates Renovate's core feature set with a larger security surface to audit.

## Decision

Adopt **self-hosted Renovate** running inside a scheduled GitHub Actions workflow in this repository (no external server).
Close [PR #1408](https://github.com/mkobit/dotfiles/pull/1408) rather than expanding custom auto-merge code.

### Why self-hosted instead of Mend's hosted app

* Mend's hosted Renovate App disables `postUpgradeTasks` for security reasons.
* Self-hosted Renovate runs inside your own trusted workflow runner, so you can explicitly allowlist narrow `postUpgradeTasks` commands via `allowedCommands` to compute and commit content-addressed hashes:
  * **Binary catalogs** (for example, `src/chezmoi/.chezmoidata/bin/fzf.toml`): 4 platform SHA-256 checksums (`darwin_arm64`, `darwin_amd64`, `linux_amd64`, `linux_arm64`).
  * **Claude** (`src/chezmoi/.chezmoidata/bin/claude.toml`): vendor `manifest.json` checksums across all 4 platforms.
  * **AI plugins** (for example, `src/chezmoi/.chezmoidata/ai/plugins/egm.toml`): `codeload.github.com` tarball `sha256` alongside the pinned commit `ref`.

## Architecture

```mermaid
flowchart LR
    S["Scheduled GitHub Actions workflow (runs from main)"] --> R["Self-hosted Renovate CLI"]
    R -->|"Standard managers"| STD["uv, github-actions, docker"]
    R -->|"customManagers (regex)"| MISE["mise.global_tools (mise.toml)"]
    R -->|"customManagers (regex)"| BIN["bin/*.toml, claude.toml, ai/plugins/*.toml"]
    BIN -->|"postUpgradeTasks (allowedCommands)"| HASH["Narrow bin-updater hash/checksum helper"]
    HASH --> PR["Complete PR commit (version + ref + sha256)"]
    STD --> PR
    MISE --> PR
    PR -->|"platformAutomerge: true (policy allows)"| GH["GitHub native auto-merge"]
    GH -->|"All required checks green"| MAIN["main (protected by ruleset)"]
```

### Responsibility split

* **Renovate owns:** update discovery, cooldowns (`minimumReleaseAge`), grouping, per-target and per-package policies (`packageRules`), version gates (`allowedVersions`, `matchCurrentVersion`, `matchUpdateTypes`), opening and updating PRs, and requesting GitHub native auto-merge (`platformAutomerge: true`).
* **Existing `bin_updater` helper owns:** only fetching/verifying content-addressed checksums and hashes when invoked by `postUpgradeTasks` (reusing `checksums.py`, Claude manifest validation, and `plugins.py` tarball hashing).
* **GitHub branch rulesets own:** enforcing that a merge happens only when all required CI checks (`lint`, `skill-filter-compat`, all three `integration` matrix legs, and `verify`) are green.

## Goals

* One system (Renovate) owns update policy, cooldowns, version gates, and auto-merge across `uv`, `github-actions`, `docker`, `mise`, binary catalogs, and AI plugins.
* Preserve full content-addressing: 4-platform binary SHA-256 checksums, Claude vendor manifest checksums, and AI plugin commit `ref` + tarball `sha256`.
* Fail closed: auto-merge is disabled globally by default and opted in per target/package with explicit version gates (for example, `ruff`/`ty` `<1.0.0`).
* Keep privileged workflows, composite actions, and `bin_updater` runtime dependencies manual-merge unless explicitly reviewed.

## Non-goals

* Building a custom auto-merge bot or maintaining `auto_merge.py` from [PR #1408](https://github.com/mkobit/dotfiles/pull/1408).
* Running an external Renovate server (self-hosted means a scheduled GitHub Actions workflow).
* Granting Renovate bypass permissions over GitHub branch protection rulesets.
* Parsing PR bodies or untrusted PR comments for version eligibility.

## Phased rollout plan

1. **Pilot standard ecosystems (read-only/PR-only first)**
   * Add a scheduled self-hosted Renovate workflow and minimal `renovate.json` covering `uv`, `docker` (with `minimumReleaseAge`), and `mise.global_tools` in `mise.toml`.
   * Keep `automerge: false` globally while validating PR noise, grouping, and cooldown parity with `.github/dependabot.yml`.
2. **Add `customManagers` + `postUpgradeTasks` for binary catalogs and AI plugins**
   * Add a narrow `bin-updater` CLI subcommand (or helper script) that only updates checksums/hashes for an already-bumped TOML file.
   * Allowlist only that exact command in Renovate's global `allowedCommands` config.
   * Validate parity with `binary-tool-updates.yml` for one binary catalog (e.g., `fzf.toml`), `claude.toml`, and one AI plugin (e.g., `egm.toml`).
3. **Retire duplicate automation**
   * Remove migrated ecosystems from `.github/dependabot.yml` and retire `binary-tool-updates.yml` once Renovate covers all tools with matching cooldowns and integrity checks.
4. **Enable `platformAutomerge: true` selectively**
   * Confirm GitHub branch protection rulesets require all CI checks and up-to-date branches (or merge queue), with no bypass for the Renovate token.
   * Start with low-risk patch updates (for example, `mise.global_tools` patch bumps and `uv` dev tools like `pytest` or `ruff < 1.0.0`).
   * Keep `github-actions`, `docker`, `claude`, `mise`, `openshell`, and major bumps manual until explicitly opted in.

## Security considerations

* **Token scoping:** Use a dedicated GitHub App or scoped token restricted to a `renovate` GitHub Environment on `main` (mirroring the current `binary-updater` environment), with no ruleset bypass.
* **Actions lockfile:** Any new workflow actions must be pinned and verified with `gh actions-lock --verify`.
* **`allowedCommands`:** Keep the Renovate `allowedCommands` regex as narrow as possible so `postUpgradeTasks` cannot execute arbitrary commands from modified repo files.
* **Docker & `openshell-image.yml`:** Ensure image build/smoke tests are required checks before ever opting `docker` into auto-merge.
* **Version-gate parity:** For `0.x` packages (such as `ruff`, `ty`), set explicit version constraints (`allowedVersions` / `matchCurrentVersion`) so `1.0.0` opens a PR without auto-merging.

## Open questions

* Use a GitHub App installation token or reuse the existing `BIN_UPDATER_TOKEN` secret pattern for the Renovate workflow?
* Should `github-actions` updates remain on Dependabot (or manual Renovate PRs) because of `.github/workflows/actions.lock` compatibility?
* Which exact `bin/*.toml` tools and `uv` packages should be in the first `platformAutomerge: true` allowlist once parity is verified?
