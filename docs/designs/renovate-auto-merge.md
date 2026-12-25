# Unified self-hosted Renovate for dependencies, binaries, mise tools, and AI plugins

* **Author:** Mike Kobit
* **Status:** Accepted
* **Date:** 2026-12-21
* **Prior exploration:** Closed [PR #1408](https://github.com/mkobit/dotfiles/pull/1408) (`Add dry-run auto-merge policy and evaluator`)

--------------------------------------------------------------------------------

## Overview

This document defines a hardened strategy to consolidate version management and green-CI auto-merge into **self-hosted Renovate** running in GitHub Actions across:

* `uv` Python dependencies (`pyproject.toml`, `src/python/*/pyproject.toml`, `uv.lock`)
* `docker` base images (`src/openshell/images/shared/Dockerfile`)
* All 27 binary catalogs (`src/chezmoi/.chezmoidata/bin/*.toml`, including `agy`, `codex`, `fzf`, `claude`, `mise`, `zellij`, `sbx`, `openshell`)
* `mise.global_tools` (split out of `bin/mise.toml` into `src/chezmoi/.chezmoidata/mise_global_tools.toml`: `python`, `java`, `bun`, `node`, `uv`, `ollama`)
* AI plugin pins (`src/chezmoi/.chezmoidata/ai/plugins/*.toml`, including `egm`, `chezmoi`, `obsidian`)

Note: upstream Renovate's `github-actions` manager **already supports `.github/workflows/actions.lock`**. `github-actions` stays on Dependabot for now so Renovate's main token never needs `workflows: write` (Renovate's native `actions.lock` support remains an optional future follow-up).

Live auto-merge is **blocked until the Minimum approval criteria** below are met. Two independent security reviews — **Gemini Neon (High)** (`egm-design`) and **Codex `gpt-6.3-astra`** — confirmed that collapsing `.github/workflows/binary-tool-updates.yml`'s existing two-job split (`generate` read-only -> `publish` with write secret) into one write-enabled Renovate container introduces concrete privilege-escalation and fail-open risks unless every mitigation below is enforced.

## Current repository security baseline (verified live)

Live `main` branch ruleset state:

| Control | Current state |
| :--- | :--- |
| Repository auto-merge | Enabled |
| Required approvals | 0 |
| Required CI checks | 5 |
| Require current base branch | **Disabled** |
| Actions lockfile verification (`verify`) | **Not required** |
| OpenShell image verification (`Build and smoke-test shared image`) | **Not required** |
| Ruleset bypass actors | None |

CI coverage note: `.github/workflows/ci.yml` verifies that changed versions install and pass integration tests on `ubuntu-24.04`, `ubuntu-24.04-arm`, and `macos-15`. However, CI does **not** currently exercise `darwin_amd64` checksums or independently verify release age / asset `updated_at` timestamps.

## Terms

* **Binary catalogs (`src/chezmoi/.chezmoidata/bin/*.toml`):** TOML files defining upstream binary downloads and per-platform SHA-256 checksums (most have 4 platforms; six catalogs such as `btop`, `chafa`, `openshell`, and `sbx` have fewer configured platforms, and `openshell.toml` also contains `[bin.openshell.microvm]`).
* **`claude.toml`:** Binary catalog that discovers versions from `anthropics/claude-code` GitHub releases and reads platform checksums from Anthropic's vendor `manifest.json` on `downloads.claude.ai`.
* **`mise.global_tools`:** Six global runtimes (`python`, `java` using Temurin LTS tags, `bun`, `node`, `uv`, `ollama`), defined in `src/chezmoi/.chezmoidata/mise_global_tools.toml`. `uv` is also pinned in `.mise/config.toml` (`locked = true`, `.mise/mise.lock`).
* **AI plugin pins (`src/chezmoi/.chezmoidata/ai/plugins/*.toml`):** Content-addressed plugin files pinning `version`, dereferenced Git commit `ref`, `codeload.github.com` tarball `sha256`, and review/release comments.
* **`actions.lock`:** Workflow dependency lockfile (`.github/workflows/actions.lock`) verified by `.github/workflows/verify-lockfile.yml` via `gh actions-lock --verify`.
* **`automerge` vs. `platformAutomerge`:** `automerge: true` marks a PR eligible for auto-merge under Renovate rules; `platformAutomerge: true` delegates the merge to GitHub's native auto-merge queue behind branch protection rulesets.
* **`allowedVersions` vs. `automerge: false`:** `allowedVersions` filters out disallowed versions so **no PR is opened**. To **open a PR while blocking auto-merge**, use `matchCurrentVersion` / `matchUpdateTypes` with `automerge: false`.

## Architecture

```mermaid
flowchart LR
    S["Scheduled GHA on main (env: renovate)"] --> R["Custom digest-pinned Renovate image (binarySource: global)"]
    R -->|"Built-in managers"| STD["uv (UV_NO_BUILD=1) + docker"]
    R -->|"Single # renovate: customManager"| MISE["mise_global_tools.toml + mise manager"]
    R -->|"Single # renovate: customManager"| CAT["bin/*.toml, claude.toml, ai/plugins/*.toml"]
    CAT -->|"postUpgradeTasks (fileFilters: packageFile)"| SYNC["/opt/bin-updater/bin-updater-sync --file <path>"]
    SYNC -->|"Trusted main baseline + host allowlist + direct hashing"| PR["PR commit"]
    STD --> PR
    MISE --> PR
    DEP["Dependabot (github-actions + actions.lock)"] --> PR
    PR -->|"Independent required CI check (diff, checksums, age)"| CHECK["Required status checks + up-to-date branch"]
    CHECK -->|"platformAutomerge: true (global force rules)"| MAIN["main (protected by ruleset)"]
```

## Required security mitigations

### 1. Credential and container boundary isolation

* **Do not rely on unsetting `RENOVATE_TOKEN` in a wrapper script.** Renovate executes `postUpgradeTasks` through `withGitEnvironment()`, which injects platform credentials via `GIT_CONFIG_*` environment variables in the same container, UID, PID namespace, and git workspace as Renovate.
* **Custom digest-pinned image:** Build `bin-updater-sync` into a custom digest-pinned image extending `ghcr.io/renovatebot/renovate:full@sha256:...` with `binarySource: "global"` (prevents runtime containerbase downloads and eliminates host Python 3.14 venv symlink mismatches). Mount `/opt/bin-updater` root-owned and `:ro`.
* **Disable dynamic execution:** In global Renovate config, set `allowShellExecutorForPostUpgradeCommands: false`, `allowPlugins: false`, `allowScripts: false`, `allowCustomCrateRegistries: false`, `onboarding: false`, `requireConfig: "required"`, and explicit `enabledManagers`.
* **No silent failure on `postUpgradeTasks`:** Renovate records nonzero post-upgrade command exits as artifact errors and can still commit changes and open a PR once a release is older than two hours (every repo cooldown is at least 2 days). In addition, `statuses: read` prevents Renovate from publishing its own commit status. **Therefore, require an independent CI validation check** that verifies every changed version, checksum, plugin `ref`, and diff against trusted `main` before auto-merge can proceed.
* **Preserve least privilege:** Restrict the workflow with `if: github.repository == 'mkobit/dotfiles' && github.ref == 'refs/heads/main'`, `persist-credentials: false`, and `environment: renovate` restricted to `main`. Use a dedicated GitHub App installation token scoped only to `mkobit/dotfiles` (`contents: write`, `pull-requests: write`, `checks: read`, `statuses: read`; **no** `workflows: write`, **no** ruleset bypass).

### 2. Trusted `main` baseline and strict validation in `bin-updater-sync`

* **Never read metadata from the PR working tree.** Read `repo`, `tag_format`, `url_format`, `manifest_url_format`, `platforms`, and `old_version` exclusively from a read-only trusted `main` baseline (`git show <trusted-sha>:<file>` or a `:ro` baseline mount).
* **Fail closed on extra edits:** Diff the working-tree file against the `main` baseline and exit nonzero if anything other than the single `version = "..."` field changed before syncing.
* **Canonical path and symlink rejection:** Validate every parent directory component (not just the leaf) and require regular files (`S_ISREG` / `O_NOFOLLOW`) inside canonical `src/chezmoi/.chezmoidata/{bin,ai/plugins}/*.toml`.
* **Strict version and URL handling:** Replace `.*` in `extractVersion` (`codex` `rust-v`, `mise` `v`) with strict per-tool version regexes inside both `# renovate:` annotations and `bin-updater-sync`. URL-encode path segments and enforce HTTPS host allowlists across redirects (`api.github.com`, `github.com`, `objects.githubusercontent.com`, `release-assets.githubusercontent.com`, `codeload.github.com`, and `downloads.claude.ai` for `claude.toml` only) with a hard download size cap.
* **Exact platform sets and multi-version catalogs:** Validate the exact configured platform set defined in each trusted catalog (do not hardcode 4 platforms — 6 catalogs including `btop`, `chafa`, `openshell`, and `sbx` have fewer). Fail closed on multi-version catalogs in `bin-updater-sync`. `openshell.toml` (`[bin.openshell.microvm]`) uses the [companion release rules](../../.github/workflows/README.md#companion-releases) of the binary updater instead.
* **Direct asset hashing and mutable-asset cooldown:** Hash all configured platform assets directly in `bin-updater-sync` (cross-checking `SHA256SUMS` when present instead of trusting manifests blindly, with case-insensitive hex normalization). Check `asset.updated_at` (or dereferenced commit date for plugins) against cooldown so mutable release assets cannot bypass `minimumReleaseAge`.
* **Preserve human review records for AI plugins:** Do **not** run `retag_comments()` automatically on unreviewed AI plugin PRs. Keep the last human-reviewed revision distinct from the proposed revision until reviewed.

### 3. Split `mise_global_tools.toml` and tighten `fileFilters`

* **Split `src/chezmoi/.chezmoidata/bin/mise.toml`:** Move `[mise.global_tools]` into `src/chezmoi/.chezmoidata/mise_global_tools.toml` so bumping `bun` or `node` never runs `bin-updater-sync` on `[bin.mise]` (which would risk rewriting `mise`'s checksums inside an auto-merging PR).
* **Single-file `fileFilters`:** Set `postUpgradeTasks.fileFilters` to `["{{{packageFile}}}"]` (never directory globs like `src/chezmoi/.chezmoidata/bin/*.toml`).
* **Anchored `allowedCommands` regex** (in global config, never `renovate.json`; never interpolate `{{{newVersion}}}`):
  ```text
  ^/opt/bin-updater/bin-updater-sync --file src/chezmoi/\.chezmoidata/(bin|ai/plugins)/[a-z0-9][a-z0-9_-]*\.toml$
  ```
* **`mise` lock and release series:** Avoid duplicate extraction on `.mise/config.toml` (`locked = true`). Preserve explicit release series from `src/chezmoi/.chezmoidata/bin-updates.toml`: Python `3.14`, Node `22`, Java Temurin `21` LTS (with custom `versioning`), Bun `1`, and the 21-day default `mise` cooldown. Update `.mise/mise.lock` atomically when `uv` updates.

### 4. Isolate `bin-updater`'s full dependency graph (`uv.lock`)

* **Block sdist code execution and fresh transitive deps:** Set `UV_NO_BUILD=1` (wheels only, no PEP 517 build-backend execution) and `UV_EXCLUDE_NEWER` aligned with `minimumReleaseAge`.
* **Protect transitive dependencies:** `pytest` shares `packaging` and `pygments` (`typer` -> `rich`) with `bin-updater` in the root `uv.lock`, alongside unpinned `hatchling`. **Decision:** keep `bin-updater` in the root `uv.lock` (no second standalone lockfile) and enforce `automerge: false` on any `uv.lock` change touching `bin-updater`'s complete transitive dependency closure (verified by CI). Require `uv lock --check` in CI (`--frozen` alone skips freshness validation).
* **Exclude Trusted Computing Base (TCB) tools:** Keep `python`, `uv`, `mise`, `chezmoi`, `hadolint`, `gh-actions-lock`, and `src/chezmoi/.chezmoidata/ai/plugins/**` under `automerge: false`.

### 5. Enforce safety rules outside `renovate.json` and fix version gates

* **Global `force` rules (not only `renovate.json`):** Enforce mandatory `automerge: false` exclusions in Renovate's global config `force` block (plus a required CI policy test on `renovate.json`), covering `renovate.json`, the Renovate workflow, `binary-tool-updates.yml`, `verify-lockfile.yml`, `ci-retry-unallocated.yml`, `ci.yml`, `openshell-image.yml`, `.github/scripts/**`, `setup-mise`, `setup-chezmoi`, `src/python/bin_updater/**`, `src/python/chezmoi_cli/**`, `src/chezmoi/.chezmoidata/ai/plugins/**`, `claude`, `mise`, `openshell`, TCB tools, `major` bumps, and `docker` until image checks align.
* **Fix pre-1.0 version gates:** Use `matchCurrentVersion: "/^v?0\\./"` (covers `v`-prefixed versions such as `zellij` `v0.46.1`) with `matchUpdateTypes: ["major", "minor"]` and `automerge: false` so breaking `0.x -> 0.(x+1)` and `0.x -> 1.0.0` bumps open PRs without auto-merging.
* **Annotation parity:** Add a CI test asserting 1:1 parity between `# renovate:` annotations (`depName`, `extractVersion`) and TOML fields (`repo`, `tag_format`) so Renovate and `bin-updater-sync` cannot drift.
* **CI load limits:** Set `prConcurrentLimit` and `prHourlyLimit` plus workflow `concurrency` (`cancel-in-progress: false`) so Renovate does not saturate the 50-minute `macos-15` matrix leg in `ci.yml`.

### 6. Harden live `main` ruleset and OpenShell image checks

* Enable **require branches to be up to date** (or merge queue) on `main`.
* Make `verify` (`Verify Actions lockfile`) a required check on `main`.
* Align `openshell-image.yml`'s `pull_request.paths` filter with its `push.paths` filter (which consumes `src/chezmoi/**`, `src/python/*/pyproject.toml`, `.chezmoiroot`, and `.gitattributes`), digest-pin BuildKit, and require `Build and smoke-test shared image` before opting image-affecting paths into auto-merge.
* Do **not** add `# renovate:` or `bin-updater-sync` editing to `src/openshell/images/shared/Dockerfile`'s hardcoded `chezmoi` v2.74.0 pin; read it from `bin/chezmoi.toml` or keep it manual.

## GitHub pre-actions (manual)

1. Merge [PR #1411](https://github.com/mkobit/dotfiles/pull/1411) and remove `.worktrees/renovate-auto-merge-design`.
2. Update the `main` branch ruleset in GitHub Settings: enable **Require branches to be up to date** (or merge queue) and require **`verify`** (`Verify Actions lockfile`).
3. Before Phase 2: create the dedicated GitHub App (installed only on `mkobit/dotfiles`: `contents: write`, `pull-requests: write`, `checks: read`, `statuses: read`; **no** `workflows: write`, **no** ruleset bypass) and the `renovate` GitHub Environment restricted to `main`.

## Phased rollout plan

1. **Phase 0 — Prerequisites**
   * Update the live `main` branch ruleset: enable up-to-date branch checks and require `verify` (`actions.lock`).
   * Split `[mise.global_tools]` out of `src/chezmoi/.chezmoidata/bin/mise.toml` into `src/chezmoi/.chezmoidata/mise_global_tools.toml`.
   * Add an independent required CI validation check that verifies changed versions, checksums, plugin `ref`s, and diff scope against trusted `main`.
2. **Phase 1 — Hardened helper and custom Renovate image**
   * Implement `bin-updater-sync` with trusted `main` baseline reading, strict diff/path/symlink checks, exact platform sets, strict HTTPS host allowlists, direct asset hashing, `asset.updated_at` cooldown enforcement, and no automatic `retag_comments()`.
   * Package `bin-updater-sync` inside the digest-pinned custom Renovate image (`binarySource: "global"`, `UV_NO_BUILD=1`, `UV_EXCLUDE_NEWER`).
   * Add `# renovate:` annotations to managed TOML files plus a CI parity test against TOML metadata.
3. **Phase 2 — Dry-run pilot (`dryRun: "full"`)**
   * Add the scheduled workflow (`environment: renovate` restricted to `main`, `if:` repo/`main` guard, `persist-credentials: false`, `actions.lock` entries), global config with `force` exclusions and anchored `allowedCommands`, and `renovate.json` (`automerge: false`).
   * Verify dry-run logs detect updates across `uv`, `docker`, `mise_global_tools.toml`, binary catalogs (`agy`, `codex`, `fzf`, `claude`), and AI plugins (`egm`) with matching cooldowns (`openshell`/`sbx` `2d`, `agy`/`codex` `5d`, `claude` `7d`, `gh-actions-lock` `10d`, `zellij` `14d`, `fzf`/`gh-stack`/`mise` `21d`, `bkt` `60d`, `uv` `14d`, `docker` `14d`/`21d`) and release series.
4. **Phase 3 — Live PR parity and single-PR cutover**
   * Validate live PRs (`automerge: false`) on `fzf`, `claude`, `egm`, `uv`, and a deliberate failing `postUpgradeTasks` case (confirming the independent required CI check blocks merge).
   * Live runs do not use `postUpgradeTasks`. [Separate jobs](../../src/renovate/README.md#catalog-checksums) calculate and commit the checksums, so the write token stays away from downloaded files. `mise` is the first catalog that uses them.
   * Remove `uv` and `docker` from `.github/dependabot.yml` and disable `.github/workflows/binary-tool-updates.yml` in one cutover PR.
   * **Rollback:** Disable the Renovate workflow schedule, re-enable `binary-tool-updates.yml`, and restore `uv`/`docker` in `.github/dependabot.yml`.
5. **Phase 4 — Selective `platformAutomerge: true`**
   * **Initial allowlist:** includes patch bumps for **`agy`, `codex`, and `fzf`** (explicitly accepting that `darwin_amd64` checksums are verified by direct asset hash only and not executed in CI, and that `fzf` output runs during shell initialization), alongside non-TCB `uv` dev packages and non-privileged catalog patch bumps.
   * Keep `claude`, `mise`, `openshell`, TCB tools, `bin-updater`'s transitive dependency closure, `ai/plugins/**`, `docker`, `github-actions`, and `major`/`0.x minor` bumps manual until explicitly opted in.

## Minimum approval criteria before enabling auto-merge

1. Preserved isolation between read-only/unprivileged validation and credentialed publication (no token theft via `GIT_CONFIG_*`, `.git/config`, `/proc`, or sdist builds).
2. Independent required CI check validates the complete proposed diff (version, checksums, plugin `ref`, allowed fields) so a failed `postUpgradeTasks` run can never merge.
3. Full isolation and protection of `bin-updater`'s complete transitive dependency graph (`UV_NO_BUILD=1`, `UV_EXCLUDE_NEWER`, separate lock or `automerge: false` closure).
4. Live `main` ruleset requires up-to-date branches (or merge queue), `verify`, and all relevant image checks with zero Renovate App bypass.
5. Mandatory `automerge: false` exclusions enforced via global `force` config (including `ai/plugins/**`, TCB tools, and `^v?0\.` `minor`/`major` gates).
6. Verified failure-path tests proving failed helpers, unexpected file edits, stale branches, and unverified platform checksums cannot auto-merge.

## Open questions

* None. All design decisions for Phases 0–4 are resolved.
