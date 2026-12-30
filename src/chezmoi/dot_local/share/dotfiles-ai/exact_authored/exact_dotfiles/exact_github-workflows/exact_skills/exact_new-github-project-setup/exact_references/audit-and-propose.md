# Audit and propose workflow

Run every inspection step in read-only mode before you propose or apply changes.

## 1. Inspect current state

Replace `OWNER` and `REPO` with the target repository slug.

```bash
# Repository security and analysis settings
gh api "repos/OWNER/REPO" --jq '.security_and_analysis'

# Default workflow token permissions
gh api "repos/OWNER/REPO/actions/permissions/workflow"

# Rulesets (branch and tag protection)
gh api "repos/OWNER/REPO/rulesets" --jq '.[] | {id, name, target, enforcement}'

# Environments and secret metadata only (never print secret values)
gh api "repos/OWNER/REPO/environments" --jq '.environments[].name'
gh api "repos/OWNER/REPO/actions/secrets" --jq '.secrets[] | {name, updated_at}'

# Dependabot vulnerability alerts and private vulnerability reporting
gh api -i "repos/OWNER/REPO/vulnerability-alerts" | head -n 1
gh api "repos/OWNER/REPO/private-vulnerability-reporting"

# Secret scanning alerts (metadata only; never include the secret field)
gh api "repos/OWNER/REPO/secret-scanning/alerts" \
  --jq '.[] | {number, state, secret_type, resolution, validity, created_at}'
```

Also inspect tracked files in the repository:

- `.github/workflows/*.yml`: verify top-level `permissions:`, confirm no workflow uses `GITHUB_TOKEN` to create or approve PRs, confirm no `pull_request_target` triggers, and confirm `uses:` uses version tags with no `# vX` or SHA-plus-comment pins.
- `.github/workflows/actions.lock`: verify existence and lock verification workflow.
- Wrangler config (if present): verify `build.command` is unset and preview configs use `preview_urls = true` with a `previews` block.
- `release-please-config.json`: verify `versioning`, `include-v-in-tag`, `draft`, and `extra-files`.
- `.github/renovate.json` and `.github/dependabot.yml`: verify updater ownership does not overlap and cooldowns match policy.

## 2. Record BEFORE values and propose changes

Present a compact table that compares current values against the standard:

| Area | Setting or file | BEFORE | Proposed AFTER | Action needed |
| --- | --- | --- | --- | --- |
| Security | `secret_scanning` | `disabled` | `enabled` | PATCH `security_and_analysis` |
| Actions | `default_workflow_permissions` | `write` | `read` | PUT `actions/permissions/workflow` |

For any open secret scanning alert:

- Report only redacted metadata (alert number, state, secret type, location type, created timestamp, and resolution).
- Recommend a resolution (`false_positive`, `used_in_tests`, or `revoked`) and wait for owner approval before dismissing it.

Ask the user for explicit approval before you run any mutating `gh api` call, push a branch, or change a repository setting.
For secrets, never ask for a value; provide `gh secret set NAME --env ENV` for the user to run.

## 3. Apply and verify

After approval:

1. Apply only the approved changes.
2. Re-read each changed endpoint with `GET` to confirm the `AFTER` value. GitHub settings can briefly show stale values because of eventual consistency; re-check once if the immediate `GET` lags.
3. Record exact `BEFORE` and `AFTER` values in the task tracker or PR description.
4. For workflow permission changes, wait for the next run of each affected workflow and confirm it passes before closing the task.
