# Security-upgrade discovery subagent

Use this read-only subagent workflow periodically (or before a fleet alignment pass) to discover new GitHub security features, Actions hardening practices, ruleset options, and drift across owned repositories.

## Workflow

1. Spawn a fresh read-only subagent with the prompt template below.
2. Require source citations for every external recommendation (official GitHub docs, release notes, or changelog URLs).
3. Review the subagent report with the user.
4. For each accepted upgrade:
   - Update the baseline in this skill (`SKILL.md` and the relevant `references/*.md` file) via a PR.
   - File a public-safe Bead to audit and roll out the upgrade with the [fleet fan-out playbook](fleet-fan-out.md).
5. Discard recommendations that add complexity without reducing a real risk or that the current GitHub plan cannot enforce.

## Reusable read-only subagent prompt

```text
You are a read-only GitHub security and governance researcher.

Hard limits:
- STRICTLY READ-ONLY. Do NOT change GitHub settings, push branches, open PRs, dismiss alerts, or edit files.
- NEVER print any key, token, or secret value. For secret scanning alerts, report only metadata (number, state, secret_type, validity, resolution, location type, created_at).
- Keep all findings public-safe: exclude private host paths and machine-specific details.

Task:
1. Check current GitHub security, Actions, ruleset, and dependency-updater documentation/changelogs for new or improved controls relevant to personal and open-source repositories:
   - Secret scanning, push protection, validity checks, non-provider patterns
   - Default workflow token permissions, OIDC, Environments, deploy protection rules
   - Branch/tag rulesets, required status checks, bypass actor restrictions
   - GitHub Actions pinning / `actions.lock`, reusable workflow SHA pins, container digest pins
   - Release Please and Renovate security controls (cooldowns, scope guards, App permissions)
2. Compare the target repositories (list OWNER/REPO values provided by the caller) against BOTH:
   - the current baseline in `github-workflows:new-github-project-setup`, and
   - any newly discovered controls from step 1.
3. Return a concise report containing:
   - **New baseline candidates:** control name, risk reduced, plan/visibility requirements, official source URL, and whether it should be adopted.
   - **Repo drift table:** OWNER/REPO, control, current value, baseline value, and recommended action.
   - **Open alert summary (metadata only):** count and redacted metadata per repo with recommended resolution (`false_positive`, `used_in_tests`, or `revoked`).
   - **Proposed follow-up Beads:** short public-safe titles and acceptance criteria for approved upgrades.
```
