# Unified self-hosted Renovate for dependencies, binaries, mise tools, and AI plugins

* **Author:** Mike Kobit
* **Status:** Proposed (after EGM review)
* **Date:** 2026-12-21
* **Prior exploration:** Closed [PR #1408](https://github.com/mkobit/dotfiles/pull/1408) (`Add dry-run auto-merge policy and evaluator`)

--------------------------------------------------------------------------------

## Overview

This document defines how to consolidate version management and green-CI auto-merge into **one tool: self-hosted Renovate** running in a scheduled GitHub Actions workflow.
Renovate owns update discovery, cooldowns (`minimumReleaseAge`), grouping, per-target and per-tool policies (`packageRules`), version gates, PR creation, and requesting GitHub native auto-merge (`platformAutomerge: true`) across:

* `uv` Python dependencies (`pyproject.toml`, `src/python/*/pyproject.toml`, `uv.lock`)
* `docker` base images (`src/openshell/images/shared/Dockerfile`)
* All 27 binary catalogs (`src/chezmoi/.chezmoidata/bin/*.toml`, including `agy`, `codex`, `fzf`, `claude`, `mise`, `zellij`, `sbx`, `openshell`)
* `mise.global_tools` (`src/chezmoi/.chezmoidata/bin/mise.toml`: `python`, `java`, `bun`, `node`, `uv`, `ollama`)
* AI plugin pins (`src/chezmoi/.chezmoidata/ai/plugins/*.toml`, including `egm`, `chezmoi`, `obsidian`)

Existing `bin_updater` Python code shrinks to a single narrow helper (`bin-updater-sync`) invoked by Renovate `postUpgradeTasks` solely to compute and commit content-addressed checksums, Claude vendor manifest hashes, and AI plugin commit `ref` + tarball `sha256` pins.

**One explicit exception:** `github-actions` stays on Dependabot until Renovate supports `.github/workflows/actions.lock` natively, so Renovate's token never needs `workflows: write`.

## Terms

* **Binary catalogs (`src/chezmoi/.chezmoidata/bin/*.toml`):** TOML files defining upstream binary downloads and 4-platform SHA-256 checksums (`darwin_arm64`, `darwin_amd64`, `linux_amd64`, `linux_arm64`).
* **`claude.toml`:** Binary catalog that discovers versions from `anthropics/claude-code` GitHub releases and reads 4-platform checksums from Anthropic's vendor `manifest.json` on `downloads.claude.ai`.
* **`mise.global_tools` (`src/chezmoi/.chezmoidata/bin/mise.toml`):** Six global runtimes (`python`, `java` using Temurin LTS tags, `bun`, `node`, `uv`, `ollama`). Note that `uv` is also pinned in `.mise/config.toml`.
* **AI plugin pins (`src/chezmoi/.chezmoidata/ai/plugins/*.toml`):** Content-addressed plugin files pinning `version`, dereferenced Git commit `ref`, `codeload.github.com` tarball `sha256`, and review/release comments.
* **`actions.lock`:** Workflow dependency lockfile (`.github/workflows/actions.lock`) verified by `.github/workflows/verify-lockfile.yml` via `gh actions-lock --verify`.
* **`automerge` vs. `platformAutomerge`:** `automerge: true` marks a PR eligible for auto-merge under Renovate rules; `platformAutomerge: true` delegates the actual merge to GitHub's native auto-merge queue behind branch protection rulesets.
* **`allowedVersions` vs. `automerge: false`:** `allowedVersions` filters out disallowed versions so **no PR is opened**. To **open a PR while blocking auto-merge** (for example, `uv 1.0.0` or `ruff 1.0.0`), use `matchCurrentVersion` / `matchUpdateTypes` with `automerge: false`.

## Lessons from closed PR #1408 and EGM review

[PR #1408](https://github.com/mkobit/dotfiles/pull/1408) was closed after prototyping custom Dependabot auto-merge orchestration. Three code security reviews and a four-reviewer EGM pass (`egm-design`, `egm-zoom-out`, `egm-comprehension`, `egm-implementation-readiness`) established the hard security requirements this Renovate design must satisfy:

1. **Preserve the trust boundary when using `postUpgradeTasks`:** Running `bin-updater-sync` inside the Renovate job must not allow a PR to execute modified workspace code or leak Renovate's write token. Install `bin-updater-sync` from trusted `main` (`github.workflow_sha`) into an immutable path outside the repo checkout (for example, `/opt/bin-updater`) before Renovate runs, and strip Renovate's write token from the subprocess environment.
2. **Prevent template/argument injection in `allowedCommands`:** Never interpolate untrusted upstream version strings (`{{{newVersion}}}`) into shell commands. Pass only `--file {{{packageFile}}}` and validate the command with an anchored global `allowedCommands` regex (`^...$`).
3. **Keep `workflows: write` off Renovate's token:** Leaving `github-actions` on Dependabot avoids granting Renovate permission to rewrite `.github/workflows/*.yml` and preserves `.github/workflows/actions.lock` verification.
4. **Enforce `packageRules` last-match-wins safety exclusions:** Always place mandatory `automerge: false` rules **last** in `renovate.json` covering `renovate.json`, `src/python/bin_updater/**`, `src/python/chezmoi_cli/**`, `bin-updater`'s direct runtime dependencies (`chezmoi-cli`, `typer`, `pydantic`, `httpx2`, `tomlkit`, `packaging`, `tenacity`), major bumps, `claude`, `mise`, `openshell`, and `docker` (until `openshell-image.yml` required checks align).
5. **Account for heterogeneous version formats in catalogs:** Catalogs mix bare versions (`agy`, `fzf`), `v`-prefixed versions (`mise`, `zellij`), custom tag prefixes (`codex` `rust-v{version}`, `jq` `jq-{version}`), and Temurin LTS strings (`java` `temurin-21.0.13+9.0.LTS`).

## Architecture

```mermaid
flowchart LR
    S["Scheduled GHA workflow on main"] --> SETUP["Install bin-updater-sync from main into /opt/bin-updater"]
    SETUP --> R["Digest-pinned self-hosted Renovate container"]
    R -->|"Built-in managers"| STD["uv + docker"]
    R -->|"Single # renovate: customManager"| MISE["mise.global_tools + .mise/config.toml"]
    R -->|"Single # renovate: customManager"| CAT["bin/*.toml, claude.toml, ai/plugins/*.toml"]
    CAT -->|"postUpgradeTasks (stripped write token)"| SYNC["/opt/bin-updater/bin-updater-sync --file <path>"]
    SYNC -->|"4-platform sha256 / manifest / ref+tarball sha256"| PR["Complete PR commit"]
    STD --> PR
    MISE --> PR
    DEP["Dependabot (github-actions + actions.lock)"] --> PR
    PR -->|"platformAutomerge: true (opted-in rules only)"| GH["GitHub native auto-merge"]
    GH -->|"All required CI checks green"| MAIN["main (protected by ruleset)"]
```

## Technical design

### 1. Single `# renovate:` `customManager` for all catalogs, `mise`, and AI plugins

Instead of maintaining fragile multi-line TOML regexes per tool, place a single standardized `# renovate:` annotation immediately above `version = "..."` in each managed TOML file:

```toml
# Examples across the repository's version formats:

# src/chezmoi/.chezmoidata/bin/fzf.toml (standard v-tag stripped by Renovate)
# renovate: datasource=github-releases depName=junegunn/fzf
version = "0.75.0"

# src/chezmoi/.chezmoidata/bin/agy.toml (bare version tag)
# renovate: datasource=github-releases depName=google-antigravity/antigravity-cli
version = "1.5.30"

# src/chezmoi/.chezmoidata/bin/codex.toml (rust-v tag prefix)
# renovate: datasource=github-releases depName=openai/codex extractVersion=^rust-v(?<version>.*)$
version = "0.177.4"

# src/chezmoi/.chezmoidata/bin/mise.toml ([bin.mise], retains leading v)
# renovate: datasource=github-releases depName=jdx/mise extractVersion=^(?<version>v.*)$
version = "v2026.11.14"

# src/chezmoi/.chezmoidata/bin/claude.toml (discovers releases via GitHub; postUpgradeTasks reads manifest.json)
# renovate: datasource=github-releases depName=anthropics/claude-code
version = "2.1.346"

# src/chezmoi/.chezmoidata/ai/plugins/egm.toml (postUpgradeTasks resolves ref + tarball sha256 + comments)
# renovate: datasource=github-releases depName=google/elephant-goldfish-model
version = "0.2.0"
```

One `customManagers` regex in `renovate.json` matches all `src/chezmoi/.chezmoidata/{bin,ai/plugins}/*.toml` files (and `.mise/config.toml` for `uv`), reading `datasource`, `depName`, optional `extractVersion`, and optional `versioning` (for `java` Temurin LTS tags).

### 2. Narrow, isolated `postUpgradeTasks` contract (`bin-updater-sync`)

Add a single subcommand `bin-updater-sync` to `src/python/bin_updater/` (reusing existing `checksums.py`, Claude manifest validation, and `plugins.py` without duplicating logic):

* **Command signature:** `/opt/bin-updater/bin-updater-sync --file {{{packageFile}}}`
* **Global Renovate `allowedCommands` regex** (stored outside `renovate.json` in the workflow's global config):
  ```text
  ^/opt/bin-updater/bin-updater-sync --file src/chezmoi/\.chezmoidata/(bin|ai/plugins)/[a-z0-9][a-z0-9_-]*\.toml$
  ```
* **`postUpgradeTasks` settings:** `executionMode: "update"`, `fileFilters: ["src/chezmoi/.chezmoidata/bin/*.toml", "src/chezmoi/.chezmoidata/ai/plugins/*.toml"]`.
* **Behavior by file type:**
  * **`bin/*.toml` (GitHub releases):** reads bumped `version` from the file, fetches/verifies all 4 platform SHA-256 checksums, and rewrites only `[bin.<tool>.github_releases.checksums]`.
  * **`bin/claude.toml`:** reads bumped `version`, fetches `downloads.claude.ai/.../manifest.json` with **no** GitHub credentials, validates all 4 platforms and binary name, and rewrites `[bin.claude.direct_release.checksums]`.
  * **`ai/plugins/*.toml`:** reads bumped `version`, dereferences the release tag to a commit `ref`, downloads and hashes the `codeload.github.com` tarball into `sha256`, and updates the review/release comment lines (`retag_comments`).
* **Fail-closed contract:**
  * Rejects any path outside canonical `src/chezmoi/.chezmoidata/{bin,ai/plugins}/*.toml` (no `..`, no symlinks).
  * Exits non-zero if any platform checksum, manifest entry, tag dereference, or archive hash fails, so Renovate **aborts** the branch/PR rather than committing stale hashes.
* **Credential isolation:** The workflow pre-installs `/opt/bin-updater` from `github.workflow_sha` (`main`) before invoking Renovate, and the wrapper script unsets `RENOVATE_TOKEN` so `bin-updater-sync` never holds write credentials (using only an optional read-only token for GitHub API rate limits).

### 3. Runtime, auth, and `renovate.json` controls

* **Runtime:** Digest-pinned Renovate container (`ghcr.io/renovatebot/renovate@sha256:...`) in a scheduled GitHub Actions workflow on `main` with `concurrency` (`cancel-in-progress: false`), `workflow_dispatch` `dry_run` input (`full` / `lookup`), and `actions.lock` verification (`gh actions-lock --verify`).
* **Global config (outside `renovate.json`):** `onboarding: false`, `requireConfig: "required"`, `repositories: ["mkobit/dotfiles"]`, anchored `allowedCommands`, and `allowScripts: false`.
* **Auth:** Dedicated GitHub App installation token in a `renovate` GitHub Environment on `main` with minimum permissions: `contents: write`, `pull-requests: write`, `checks: read`, `statuses: read` — explicitly **no** `workflows: write` and **no** ruleset bypass. (Using a GitHub App token ensures Renovate PRs trigger CI workflows, unlike default `GITHUB_TOKEN`.)
* **CI load limits:** Configure `prConcurrentLimit` and `prHourlyLimit` so Renovate does not saturate the 50-minute `macos-15` integration matrix leg in `ci.yml`.
* **Policy parity & version gates (`renovate.json`):**
  * Global defaults: `automerge: false`, `platformAutomerge: true`.
  * Cooldowns (`minimumReleaseAge`): preserve per-tool cooldowns from `src/chezmoi/.chezmoidata/bin-updates.toml` (`agy`/`codex`/`sbx` `5d`, `claude` `7d`, `gh-actions-lock`/`openshell` `10d`, `zellij` `14d`, `fzf`/`gh-stack`/`mise` `21d`, `bkt` `60d`, `uv` `14d`, plus a new `14d` or `21d` cooldown for `docker`).
  * Version gates (open PR, block auto-merge): for pre-1.0 tools such as `uv`, `ruff`, `ty`, `codex`, or `fzf`, use `matchCurrentVersion: "/^0\\./"` with `matchUpdateTypes: ["major"]` and `automerge: false` so `1.0.0` opens a PR without auto-merging.
  * **Last-match-wins safety tail:** Place `automerge: false` overrides **last** in `packageRules` for `renovate.json`, `src/python/bin_updater/**`, `src/python/chezmoi_cli/**`, `bin-updater`'s direct runtime deps, `major` bumps, `claude`, `mise`, `openshell`, and `docker` (until `openshell-image.yml` required checks align).

## Phased rollout plan

1. **Build `bin-updater-sync` and annotate catalogs (`# renovate:`)**
   * Implement and unit-test `bin-updater-sync` (binary checksums, `claude.toml` manifest, AI plugin `ref` + `sha256` + comment retag, path/symlink rejection, non-zero exit on partial failure).
   * Add `# renovate:` annotations to `src/chezmoi/.chezmoidata/{bin,ai/plugins}/*.toml` and `.mise/config.toml`.
2. **Dry-run pilot across all targets (`dryRun: "full"`)**
   * Add the digest-pinned Renovate workflow, `/opt/bin-updater` bootstrap from `main`, global config with anchored `allowedCommands`, `renovate.json` (`automerge: false`), and `actions.lock` entries.
   * **Exit criteria:** Dry-run logs detect updates across `uv`, `docker`, `mise.global_tools`, binary catalogs (`agy`, `codex`, `fzf`, `claude`), and AI plugins (`egm`) with matching cooldowns and zero `github-actions` edits.
3. **Parity validation and single-PR cutover**
   * Validate live PRs (with `automerge: false`) on one catalog binary (`fzf`), `claude`, one AI plugin (`egm`), and `uv` to confirm diff shape, checksums, and automatic CI triggers (`Lint and type check`, `skill-filter-compat`, 3 `integration` matrix legs, `verify`).
   * Remove `uv` and `docker` from `.github/dependabot.yml` and disable `.github/workflows/binary-tool-updates.yml` in one cutover PR (preventing duplicate PRs).
   * **Rollback:** Disable the Renovate workflow schedule, re-enable `binary-tool-updates.yml`, and restore `uv`/`docker` in `.github/dependabot.yml`.
4. **Enable `platformAutomerge: true` selectively**
   * Verify exact GitHub check-run names in the `main` branch ruleset (and confirm no bypass for the Renovate App).
   * Opt in low-risk tools first (for example, `fzf`, `bat`, `fd`, `ripgrep`, `mise.global_tools` patches, and `pytest` patches), then expand per tool (for example, `agy`, `codex` with explicit version gates).
   * Keep `claude`, `mise`, `openshell`, `bin-updater` runtime deps, `docker`, `github-actions`, and major bumps manual until explicitly opted in.

## Open questions

* Confirm the initial `platformAutomerge: true` opt-in list for Phase 4 (which binary tools like `agy`, `codex`, `fzf` should auto-merge on patch/minor vs. stay PR-only).
* Decide whether to align `openshell-image.yml`'s `pull_request.paths` filter with its `push.paths` filter so `Build and smoke-test shared image` can safely gate `docker` auto-merge later.
* Confirm whether `src/openshell/images/shared/Dockerfile`'s hardcoded `chezmoi` v2.74.0 pin should also get a `# renovate:` annotation.
