# Renovate and `bin-updater` strategy for automated upgrades and auto-merge

* **Author:** Mike Kobit
* **Status:** Proposed (after EGM review)
* **Date:** 2026-12-20
* **Prior exploration:** Closed [PR #1408](https://github.com/mkobit/dotfiles/pull/1408) (`Add dry-run auto-merge policy and evaluator`)

--------------------------------------------------------------------------------

## Overview

This document records the architecture and rollout plan for safely auto-merging automated upgrades on green CI, incorporating findings from [PR #1408](https://github.com/mkobit/dotfiles/pull/1408) and a four-reviewer EGM pass (`egm-design`, `egm-zoom-out`, `egm-comprehension`, and `egm-implementation-readiness`).

Rather than building custom auto-merge orchestration on top of Dependabot, adopt **self-hosted Renovate** (run on a schedule in GitHub Actions) for **`uv` and `docker`**, keeping:

* **Dependabot** for `github-actions` (until Renovate natively supports `.github/workflows/actions.lock`), and
* **`bin-updater`** for the custom checksummed catalogs (`src/chezmoi/.chezmoidata/bin/*.toml`, `claude.toml`), `mise` global tools (`src/chezmoi/.chezmoidata/bin/mise.toml`), and AI plugin pins (`src/chezmoi/.chezmoidata/ai/plugins/*.toml`).

Migrating `bin-updater` catalogs onto Renovate `customManagers` + `postUpgradeTasks` is explicitly **deferred** as an optional later phase because collapsing `bin-updater`'s existing two-job trust boundary (`generate` read-only -> `publish` with write secret) into a single Renovate runner adds risk and complexity without a proven payoff yet.

## Terms

* **Binary catalogs (`src/chezmoi/.chezmoidata/bin/*.toml`):** TOML files defining upstream binary downloads and 4-platform SHA-256 checksums (`darwin_arm64`, `darwin_amd64`, `linux_amd64`, `linux_arm64`).
* **`claude.toml`:** Separate binary catalog using Anthropic's vendor `manifest.json` on `downloads.claude.ai` instead of GitHub releases.
* **`mise` / `mise.global_tools`:** Tool version manager configured in `src/chezmoi/.chezmoidata/bin/mise.toml` (6 tools: `python`, `java` using Temurin LTS tags, `bun`, `node`, `uv`, `ollama`).
* **AI plugin pins (`src/chezmoi/.chezmoidata/ai/plugins/*.toml`):** Content-addressed plugin definitions pinning both Git commit `ref` and `codeload.github.com` tarball `sha256` (for example, `egm.toml`).
* **`bin-updates.toml`:** Update policy file (`src/chezmoi/.chezmoidata/bin-updates.toml`) holding per-tool cooldowns and `mise` release-series regexes.
* **`actions.lock`:** Workflow dependency lockfile (`.github/workflows/actions.lock`) verified by `.github/workflows/verify-lockfile.yml` via `gh actions-lock --verify`.
* **`BIN_UPDATER_TOKEN` / `binary-updater` environment:** Scoped write token (`Contents` + `Pull requests` write) restricted to the `binary-updater` GitHub Environment on `main`, used by `.github/workflows/binary-tool-updates.yml`.
* **`automerge` vs. `platformAutomerge`:** In Renovate, `automerge: true` lets Renovate decide to merge an eligible PR; `platformAutomerge: true` delegates the merge to GitHub's native auto-merge queue behind branch protection rulesets.
* **`allowedVersions` vs. `automerge: false`:** `allowedVersions` filters out disallowed versions so **no PR is opened**. To **open a PR for a version while blocking auto-merge**, use `matchCurrentVersion` / `matchUpdateTypes` with `automerge: false`.
* **EGM-lite:** A parallel review pass using four independent reviewer personas (`egm-design`, `egm-zoom-out`, `egm-comprehension`, and `egm-implementation-readiness`).

## The problem

The repository currently runs two separate upgrade mechanisms:

1. **Dependabot** (`.github/dependabot.yml`) for `uv`, `github-actions`, and `docker`.
2. **Custom `bin-updater` workflow** (`.github/workflows/binary-tool-updates.yml` and `src/python/bin_updater/`) for binary catalogs, `mise.global_tools`, and AI plugin pins.

We want to auto-merge safe updates only when CI is green, with per-target and per-package policies and version gates (for example, opening a PR for a major bump such as `ruff 1.0.0` while blocking auto-merge).

### Lessons from closed PR #1408

[PR #1408](https://github.com/mkobit/dotfiles/pull/1408) was closed after prototyping a custom policy evaluator (`auto_merge.py`) and read-only `pull_request_target` dry-run workflow. Three independent security reviews showed that the hard problem is safely orchestrating merges around Dependabot, not comparing version numbers:

* **Trusted diff derivation:** Never trust PR bodies or caller-supplied candidate JSON. Every candidate must come from trusted `base` and `head` contents, including transitive changes in `uv.lock`.
* **Provenance and race conditions:** Checking `pull_request.user.login` only verifies who opened the PR, not who pushed later commits. Eagerly enabling auto-merge risks merging an ineligible commit on `synchronize` unless checks verify GitHub-verified commit provenance, bind evaluation to `base` and `head` SHAs, and pass `expectedHeadOid` at merge time.
* **Trust-boundary exclusions:** Auto-merge must never cover privileged workflows (`binary-tool-updates.yml`, `verify-lockfile.yml`, `ci-retry-unallocated.yml`, `ci.yml`, `openshell-image.yml`, and any Renovate workflow), composite actions executed by privileged jobs (`setup-mise`, `setup-chezmoi`), `.github/scripts/**`, `renovate.json`, shared `actions.lock` without per-entry validation, or `bin_updater`/`chezmoi_cli` manifests and their runtime/transitive dependencies.
* **Input and log hygiene:** Validate paths canonically (reject control characters, `./`, trailing `/`, `..`, symlinks, and unexpected `previous_filename`), normalize package names (PEP 503 for `uv`, lowercase for GitHub Actions), reject empty version specifiers (including `","`), reject prerelease/dev/local/post releases by default, and neutralize Markdown code fences and legacy `##[` Actions runner commands in logs.
* **Repository facts learned:**
  * `uv` is managed by `mise` (`.mise/config.toml` and `src/chezmoi/.chezmoidata/bin/mise.toml`), not in `uv.lock`. `ruff` and `ty` are grouped in `astral` in `.github/dependabot.yml`.
  * `src/openshell/images/shared/Dockerfile` pins `public.ecr.aws/docker/library/debian:bookworm-slim@sha256:e67eeead...` (plus a hardcoded `chezmoi` v2.74.0 tarball URL and SHA-256). `.github/dependabot.yml` currently has no `cooldown` for `docker`.
  * `ci.yml` defines job `lint` with display name `Lint and type check`, `skill-filter-compat`, and 3 `integration` matrix legs (including `macos-15`, 50-minute timeout). `openshell-image.yml` (`Build and smoke-test shared image`) uses a `pull_request.paths` filter that omits `src/chezmoi/**`, `src/python/*/pyproject.toml`, `.chezmoiroot`, and `.gitattributes`, so check-run requirements must be verified before enabling `docker` auto-merge.

## Decision

1. **Adopt self-hosted Renovate in GitHub Actions for `uv` and `docker` only** (starting in `dryRun: "full"` mode, then cutting over cleanly from `.github/dependabot.yml`).
2. **Keep `github-actions` on Dependabot** because `.github/workflows/actions.lock` requires `gh actions-lock --verify` (`owner_id`, `repo_id`, commit SHAs) and Renovate does not generate `actions.lock` natively. Excluding `workflows: write` from Renovate's token enforces this boundary.
3. **Keep `bin-updater` for `bin/*.toml`, `claude.toml`, `ai/plugins/*.toml`, and `mise.global_tools`** to preserve its existing two-job trust boundary (`generate` read-only -> `publish` in `binary-updater` environment).
4. **Defer `customManagers` + `postUpgradeTasks` migration** until standard-ecosystem Renovate proves worth the added runner surface.
5. **Keep PR #1408 closed** rather than maintaining custom Dependabot auto-merge orchestration.

## Architecture

```mermaid
flowchart LR
    subgraph REN["Self-hosted Renovate (scheduled GHA on main)"]
        R["Digest-pinned Renovate container"]
    end
    subgraph BIN["Existing bin-updater (2-job split)"]
        G["generate (contents: read)"] -->|"artifact"| P["publish (binary-updater env)"]
    end
    DEP["Dependabot"] -->|"github-actions + actions.lock"| PR["Pull requests"]
    R -->|"uv + docker (minimumReleaseAge + packageRules)"| PR
    P -->|"bin/*.toml, claude.toml, mise.toml, ai/plugins/*.toml"| PR
    PR -->|"platformAutomerge: true (opted-in rules only)"| GH["GitHub native auto-merge"]
    GH -->|"All required CI checks green"| MAIN["main (protected by ruleset)"]
```

### Responsibility split

| System | Owns | Permissions / boundary |
| :--- | :--- | :--- |
| **Self-hosted Renovate** | `uv` and `docker` discovery, cooldowns (`minimumReleaseAge`), grouping, `packageRules`, `automerge: false` safety gates, and `platformAutomerge: true` for opted-in updates | Dedicated GitHub App (preferred) or scoped token in `renovate` environment on `main`: `contents: write`, `pull-requests: write`, `checks: read`, `statuses: read`. **No** `workflows: write`, **no** ruleset bypass. |
| **Dependabot** | `github-actions` updates and matching `.github/workflows/actions.lock` entries | Existing Dependabot config (21-day cooldown, manual merge). |
| **`bin-updater`** | Binary catalogs, `claude.toml`, `mise.global_tools`, and AI plugin pins (`version` + `ref` + `sha256` + comment retags) | Existing `generate` (`contents: read`) -> `publish` (`binary-updater` env, `BIN_UPDATER_TOKEN`). |
| **GitHub branch rulesets** | Guaranteeing merges occur only when all required CI checks are green and up to date | Exact required check names verified before Phase 3. |

## Implementation contract (Phase 1: `uv` + `docker`)

### Runtime and global runner config

* **Runtime:** Run a digest-pinned Renovate container image (`ghcr.io/renovatebot/renovate@sha256:...`) in a scheduled GitHub Actions workflow on `main`. Do not use floating tags or `npx renovate`.
* **Workflow controls:** Add `concurrency` (`cancel-in-progress: false`), weekly schedule aligned with Dependabot, and `workflow_dispatch` input supporting `dry_run` (`full` or `lookup`).
* **Global config (outside repo `renovate.json`):** Set `onboarding: false`, `requireConfig: "required"`, `repositories: ["mkobit/dotfiles"]`, and `allowedCommands: []` (no `postUpgradeTasks` in Phase 1).
* **Auth:** Use a dedicated GitHub App installation token (note: default `GITHUB_TOKEN` will not trigger `pull_request` CI workflows). Do not reuse `BIN_UPDATER_TOKEN`. Remember that restricting the secret to the `renovate` GitHub Environment on `main` protects against branch-ref misuse, not against a compromised `renovate.json` already merged to `main`.
* **CI cost limits:** Set `prConcurrentLimit` and `prHourlyLimit` so Renovate does not saturate the 50-minute `macos-15` integration matrix leg in `ci.yml`.
* **Actions lockfile:** Pin the new workflow's own actions and verify with `gh actions-lock --verify`.

### Repo `renovate.json` parity rules

* `enabledManagers`: `["pep621", "dockerfile"]` (plus `uv` lockfile maintenance via Renovate's `uv` support; explicitly exclude `github-actions`).
* `automerge: false` and `platformAutomerge: true` globally (fail closed).
* `minimumReleaseAge`: `14 days` for `uv` (matching `.github/dependabot.yml`), and add an explicit cooldown (for example, `14 days` or `21 days`) for `docker`.
* Group parity with `.github/dependabot.yml`: `astral` (`ruff`, `ty`), `pytest` (`pytest`, `pytest-*`), `trusted-libs` (`pydantic`, `pydantic-*`), `whenever` (`whenever`), and `python-dependencies` (`*`).
* **Rule ordering invariant:** Renovate evaluates `packageRules` **last-match-wins**. Place mandatory `automerge: false` safety overrides **last** in `packageRules`, covering:
  * `renovate.json` and the Renovate workflow
  * `src/python/bin_updater/**`, `src/python/chezmoi_cli/**`, and `bin-updater`'s direct runtime dependencies (`chezmoi-cli`, `typer`, `pydantic`, `httpx2`, `tomlkit`, `packaging`, `tenacity`)
  * `major` updates (`matchUpdateTypes: ["major"]`) and `0.x` -> `1.0.0` transitions (for example, `ruff` and `ty` with `matchCurrentVersion: "/^0\\./"` and `automerge: false` on `minor`/`major` so `1.0.0` still opens a PR without auto-merging)
  * `docker` updates until `openshell-image.yml` path filters and required checks are aligned.

## Phased rollout plan

1. **Dry-run pilot (`uv` + `docker`)**
   * Add the digest-pinned Renovate workflow, global config, `renovate.json` (`automerge: false`), and `actions.lock` entries.
   * Run with `dryRun: "full"` (zero duplicate PRs alongside Dependabot).
   * **Exit criteria:** Dry-run logs match Dependabot cooldowns (`14d` `uv`, new `docker` cooldown), groupings, and lockfile behavior with zero `github-actions` or `bin/*.toml` modifications.
2. **Cut over `uv` and `docker` from Dependabot (single PR)**
   * Switch Renovate out of dry-run with `automerge: false`, and remove `uv` and `docker` from `.github/dependabot.yml` in the same PR so both systems never open duplicate PRs.
   * **Exit criteria:** Renovate opens PRs that trigger all required CI checks automatically (`lint` / `Lint and type check`, `skill-filter-compat`, 3 `integration` matrix legs, `verify`).
   * **Rollback:** Disable the Renovate workflow schedule, close open Renovate PRs, and restore the `uv`/`docker` entries in `.github/dependabot.yml`.
3. **Enable `platformAutomerge: true` selectively**
   * Confirm exact GitHub check-run names in the `main` ruleset (including `Build and smoke-test shared image` if `docker` is ever opted in) and confirm no bypass for the Renovate token.
   * Opt in low-risk `uv` dev packages first (for example, `pytest` patch bumps).
   * Keep `bin-updater` runtime/transitive deps, `docker`, `github-actions`, and major/pre-1.0 jumps manual.
4. **Deferred / optional: migrate `bin-updater` catalogs onto Renovate**
   * Only pursue if maintaining `bin-updater` PR creation causes real toil.
   * Requires specifying before implementation:
     * Exact anchored `allowedCommands` regex in global Renovate config (never `renovate.json`), rejecting shell chaining and validating Handlebars inputs (`{{{packageFile}}}`, `{{{newVersion}}}`).
     * Executing `postUpgradeTasks` from a trusted `main` checkout of `bin-updater` with write tokens stripped from its subprocess environment.
     * Exact `bin-updater` post-upgrade CLI contract covering tag -> dereferenced commit `ref` -> tarball `sha256` -> comment retag (`plugins.py`), `claude.toml` vendor manifest datasource, `v`-prefix handling (`mise.toml` vs `fzf.toml`), `java` Temurin versioning, `.mise/config.toml` / `.mise/mise.lock` drift, and fail-closed error handling when any platform checksum fails.

## Goals

* Use Renovate natively for `uv` and `docker` cooldowns, grouping, version gates, and `platformAutomerge: true`.
* Keep `github-actions` safe with `.github/workflows/actions.lock` verification.
* Preserve `bin-updater`'s two-job trust boundary and full content-addressing for binary catalogs, Claude manifests, and AI plugins.
* Fail closed: global `automerge: false`, strict `packageRules` ordering (`automerge: false` overrides last), no ruleset bypass, and no `workflows: write` on Renovate's token.

## Non-goals

* Building or maintaining custom Dependabot auto-merge orchestration (closed [PR #1408](https://github.com/mkobit/dotfiles/pull/1408)).
* Running an external Renovate server (self-hosted means a scheduled GitHub Actions workflow).
* Collapsing `bin-updater`'s `generate`/`publish` trust boundary into Renovate `postUpgradeTasks` in Phase 1.
* Parsing PR bodies or untrusted PR comments for version eligibility.

## Open questions

* Exact `renovate.json` `uv` dev packages to include in the first `platformAutomerge: true` allowlist in Phase 3 (for example, `pytest` patches only vs. `whenever` patches).
* Whether to align `openshell-image.yml`'s `pull_request.paths` filter with its `push.paths` filter so `Build and smoke-test shared image` can become a safe required check.
