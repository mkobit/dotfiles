---
name: new-github-project-setup
description: >-
  Bootstrap new GitHub repositories, audit and align existing repositories, fan out
  approved upgrades across a fleet, and discover new security or governance improvements.
  Covers CalVer, Release Please, Renovate, GitHub security settings, and branch/tag rulesets.
---

# New GitHub project setup

Use this skill for the full lifecycle of GitHub repository standards:

1. **Bootstrap** a new repository with the standard baseline.
2. **Audit and propose** changes for an existing repository or a fleet of repositories.
3. **Discover and evolve** the baseline by running a read-only security-upgrade discovery subagent and feeding approved improvements back into this skill and Beads.

## Core rules

- Start every audit, discovery run, or fleet check in read-only mode.
- Record exact `BEFORE` values before you propose any change.
- Ask the user for explicit approval before you mutate repository settings, environments, rulesets, branches, tags, PRs, or alerts.
- Never print, copy, or commit a key, token, or secret value. For secret scanning alerts, report only metadata (number, state, secret type, validity, resolution, location type, timestamp).
- Never merge `release-please` PRs or start a release without explicit maintainer approval.
- Keep private and machine-specific details out of public repositories, PRs, commits, and Beads.

## Standard baseline

1. **Versioning and releases:** Use unprefixed UTC CalVer tags (for example `2026.11.5`) unless an ecosystem or downstream contract requires SemVer. Configure Release Please with `draft: true`, conventional commit changelog sections, and a `main`-only Environment for its token.
2. **Security settings:** Enable `secret_scanning` and `secret_scanning_push_protection` on public repositories. Set default workflow token permissions to `read` and `can_approve_pull_request_reviews` to `false`. Declare explicit top-level `permissions:` in every workflow.
3. **Branch and tag protection:** Protect `main` with a ruleset enforcing required checks and blocking force pushes and deletions. Protect release tags from deletion and force updates. Never grant an updater app a ruleset bypass.
4. **Dependency updaters:** Give each dependency one updater (Renovate for packages/binaries; Dependabot for GitHub Actions and `actions.lock`). Keep automation tokens in branch-restricted Environments with no `workflows` write permission.
5. **Workflow lockfiles:** Pin GitHub Actions with full release tags and `.github/workflows/actions.lock`, verified with read-only permissions on pull requests.

## Choose a reference

- [Security settings and rulesets](references/security-and-rulesets.md) when you configure or check `security_and_analysis`, default workflow permissions, Environments, branch/tag rulesets, or `actions.lock`.
- [Release Please, CalVer, and Renovate](references/release-and-renovate.md) when you set up CalVer, `release-please-config.json`, `.release-please-manifest.json`, conventional commits, Renovate cooldowns, or auto-merge preconditions.
- [Audit and propose workflow](references/audit-and-propose.md) when you inspect one repository, build a before/after report, apply approved changes, or verify results.
- [Fleet fan-out playbook](references/fleet-fan-out.md) when you audit multiple repositories, group drift, and roll out approved upgrades safely across the fleet.
- [Security-upgrade discovery subagent](references/security-upgrade-discovery.md) when you research new GitHub security features, Actions hardening practices, or drift across owned repositories to update this baseline.
