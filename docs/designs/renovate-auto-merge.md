# Dependency update and auto-merge policy

* **Status:** Policy accepted. In this repository, auto-merge is off until the [preconditions](#preconditions) are complete.
* **Decision date:** 2026-12-26. This replaces the 2026-12-25 decision that denied auto-merge by default.
* **Tracking:** Beads `dotfiles-264`

## Policy

* Auto-merge is the default for patch and minor updates.
  An update is manual when a passed build does not show that it is safe.
* Each dependency has one updater.
  Renovate updates all dependencies except GitHub Actions.
  Dependabot updates GitHub Actions together with `actions.lock`, and a person merges them.
  Until each dependency moves to Renovate, its current updater keeps it.
* The Renovate App has no `workflows` permission.
  Renovate merges its own PRs, so it must not be able to change the workflows that check them.
* Each repository has its own workflow and rules.
  Some duplication between repositories is acceptable.
* Updates run weekly with a 21-day release cooldown, unless the [groups](#update-groups) give a different one.
* A repository that cannot enforce required checks does not use auto-merge.

## Repositories

| Repositories | Updater | Auto-merge |
| :--- | :--- | :--- |
| `dotfiles`, `chezmoi-skills`, `canopy`, `bases-chartkit`, `routine-flow`, `ublock-ux-filters`, `storagemaxxing`, `allbugsarefixed` | Renovate | Yes |
| `homelab` | Renovate | Not yet: it has no required checks, and its updates can change live machines |
| `rulette` (paused), the two Jenkins repositories | Dependabot | No |
| Private repositories | Dependabot, quarterly or yearly | No: GitHub does not enforce required checks on the current plan |

Private repositories must have `actions.lock`, a workflow that verifies it, and a lock for each package manager.

## Update groups

| Group | Cooldown | Auto-merge |
| :--- | :--- | :--- |
| Development tools, for example `cspell`, ESLint, `ruff`, `ty`, `pytest` | 21 days | Patch and minor, also `0.x` minor |
| Libraries, for example `remeda`, `zod`, `effect`, `react` | 21 days | Patch and minor; `0.x` minor is manual |
| Runtimes and command-line tools, for example Bun, `shellcheck`, `jq` | 21 days | Patch and minor; `0.x` minor is manual |
| Beads | 21 days | Patch only: a minor update can need a database upgrade |
| `sbx`, `openshell` | 2 days, daily | No: releases change fast, and they are the sandbox boundary |
| `agy`, `claude`, `codex` | 5 days | No: agents can read credentials and change code |
| AI plugins and agent skills | 21 days | No: their text instructs agents, and CI cannot check it |
| GitHub Actions, Docker images, Renovate config | 21 days | No: they control CI or guests |
| All major updates | As for the group | No: one PR for each |

Packages that must have the same version, such as `react` and `react-dom`, share one PR.

## Manual tools in this repository

These tools stay manual here, because a bad release affects the host immediately or has access to credentials.
All other binaries follow the groups above.

| Dependency | Reason |
| :--- | :--- |
| `fzf`, `starship`, `zoxide`, `zellij` | The shell evaluates their output at startup |
| `gh`, `gh-stack` | They use GitHub credentials |
| `gh-actions-lock` | It writes the lock that protects GitHub Actions |
| `betterleaks` | It is a security control |
| `delta` | Git starts it for each diff |
| `nvim` | It loads plugins and is the default editor |
| `chafa` | Its catalog has no Renovate annotation |
| `pi` | It is an agent |
| `mise`, `uv`, `chezmoi` | They install other software. The `mise` cooldown is 14 days |

## Required checks on `main`

* `Lint and type check`
* `skill-filter-compat`
* `integration (ubuntu-24.04)`
* `integration (ubuntu-24.04-arm)`
* `Validate catalog updates`

`Validate catalog updates` stops a merge when a PR changes a version without its checksums.
On updater branches (`renovate/` and `automation/`), it also stops a merge when a PR changes other catalog fields.
Auto-merge can apply only to updater branches.
The ruleset has no bypass actor.

These criteria from the earlier design are not necessary:

* **Branches must be up to date.**
  Checks run on GitHub's test merge, and each update changes only its own pins.
* **`verify` for `actions.lock`.**
  The Renovate App has no `workflows` permission, so it cannot change the lock or a workflow.
* **OpenShell image check.**
  Docker images are manual.

## Controls on the updater

An updater must not be able to weaken the checks that permit its merge.

* The Renovate App has no `workflows` permission and no ruleset bypass.
* The live run takes its global configuration from trusted `main`.
  Its `force` block has priority over [renovate.json](../../.github/renovate.json).
  It permits no post-upgrade commands.
* [Separate jobs](../../src/renovate/README.md#catalog-checksums) calculate checksums and write them.
  The write token stays away from downloaded files.
* `Validate catalog updates` runs its validator from trusted `main`, not from the PR.
* The App can still write files that other required checks use, such as `.github/scripts/` and `.github/actions/`.
  The [scope check](#preconditions) must close this gap before auto-merge starts.

## Accepted risks

* A bad release can reach the host at the next `chezmoi apply` without a human review.
  The cooldown gives upstream users time to find it, but does not prove that it is safe.
* macOS integration is not a required check, and CI does not run Intel macOS binaries.
  Their checksums come from the downloaded files only.

## Preconditions

These apply to this repository, because its updates reach the host at the next `chezmoi apply`.

1. Renovate owns the allowed dependencies and has opened correct PRs for them.
2. Allowed updates have their own Renovate groups and branch prefix.
   One group must not mix updates that can auto-merge with manual updates.
3. A scope check runs from trusted `main` as part of a required check.
   For the auto-merge branch prefix, it fails on a file, package, or update type that the [groups](#update-groups) or the [manual tools](#manual-tools-in-this-repository) keep manual.
   It also fails on a release that is less than 21 days old, including indirect packages in `uv.lock`.
4. Required Linux CI runs each binary that can auto-merge, for example with `--version`.
   Most current tests check only that the binary is on `PATH`.
5. Tests show that these PRs cannot merge: missing checksums, an extra file, a manual package, and a failed binary.

## Rollout in this repository

1. Complete the preconditions with auto-merge off.
2. Enable auto-merge for the binaries, and watch one PR from creation to merge.
   Confirm that the `main` ruleset accepts a PR from the App without an extra approval.
3. Enable it for the Python dependencies.
4. To stop, set `automerge` and `platformAutomerge` to `false` in [config-live.json](../../src/renovate/config-live.json), and disable auto-merge on open PRs.

## Sources

* [Renovate automerge](https://docs.renovatebot.com/key-concepts/automerge/)
* [Renovate minimum release age](https://docs.renovatebot.com/key-concepts/minimum-release-age/)
* [GitHub required status checks](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets#require-status-checks-to-pass-before-merging)
