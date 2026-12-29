---
name: new-github-project-setup
description: >-
  Set up, audit, or align a GitHub repository with standard versioning, security,
  rulesets, Release Please, and Renovate conventions.
  Use when creating a repository, checking repo drift, or preparing a setup proposal.
---

# New GitHub project setup

Start in read-only mode.
Inspect the repository settings, rulesets, workflows, and release or dependency configs against the standard below.
Record the exact current values before you propose any change.
Ask the user for approval before you change repository settings, environments, rulesets, branches, or alerts.

Never print, copy, or commit a key, token, or secret value.
When you report secret scanning alerts, include only metadata: alert number, state, secret type, resolution, validity, location type, and timestamp.
Keep private and machine-specific details out of public repositories, PRs, commits, and issues.

## Standard baseline

1. **Versioning:** Use unprefixed UTC CalVer tags (for example `2026.11.5`) for new projects unless an ecosystem or downstream contract requires SemVer.
2. **Security settings:** Enable `secret_scanning` and `secret_scanning_push_protection` on public repositories. Set default workflow token permissions to `read` and set `can_approve_pull_request_reviews` to `false`. Give each workflow explicit top-level `permissions`.
3. **Branch and tag protection:** Protect the default branch with a ruleset that enforces required status checks and blocks force pushes and deletions. Protect release tags from deletion and force updates. Do not add an updater app as a ruleset bypass actor.
4. **Release Please and Renovate:** Give each dependency one updater. Keep automation tokens in branch-restricted GitHub Environments (not repository-level secrets) and prevent updater apps from modifying workflow files or bypassing required checks.
5. **Workflow lockfiles:** Pin GitHub Actions with full release tags and `actions.lock`, and keep Dependabot responsible for updating Actions and the lockfile together.

## Choose a reference

- [Security settings and rulesets](references/security-and-rulesets.md) when you check or configure `security_and_analysis`, default workflow permissions, Environments, branch or tag rulesets, or `actions.lock`.
- [Release Please and Renovate alignment](references/release-and-renovate.md) when you configure CalVer, `release-please-config.json`, Renovate cooldowns, or auto-merge preconditions.
- [Audit and propose workflow](references/audit-and-propose.md) when you inspect an existing repository, build a before/after report, or verify applied changes.
