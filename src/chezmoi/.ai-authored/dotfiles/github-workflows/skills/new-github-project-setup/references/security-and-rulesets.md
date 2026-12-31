# Security settings and rulesets

Use these settings for new repositories and when aligning existing repositories.

## Repository security

| Setting | Standard | Notes |
| --- | --- | --- |
| `secret_scanning` | `enabled` | Turn on for public repositories. On private repositories, confirm plan support first. |
| `secret_scanning_push_protection` | `enabled` | Blocks pushes that contain supported secret patterns. |
| `dependabot_alerts` / `vulnerability-alerts` | `enabled` | Reports known vulnerabilities in dependencies. |
| `dependabot_security_updates` | `enabled` | Opens automated security update pull requests where supported. |
| `private_vulnerability_reporting` | `enabled` | Lets researchers report vulnerabilities privately on public repositories. |
| `default_workflow_permissions` | `read` | Limits `GITHUB_TOKEN` by default so workflows request only what they need. |
| `can_approve_pull_request_reviews` | `false` | Stops `GITHUB_TOKEN` from creating or approving pull requests. |

Before you switch `default_workflow_permissions` to `read`, inspect every workflow file under `.github/workflows/`:

- Confirm each workflow declares top-level `permissions:` (use `{}` when no token access is needed).
- Confirm no workflow relies on the default `GITHUB_TOKEN` to create or approve a pull request.
- Use a scoped token stored in a branch-restricted GitHub Environment or a GitHub App installation token for release or updater workflows.

## Environments and secrets

- Restrict environments that hold write tokens (for example, `release-please`, `renovate`, or `binary-updater`) to the default branch (`main`).
- Store automation tokens at the environment scope, not as repository-level secrets.
- Never print secret values when auditing environments. Read only secret names and `updated_at` timestamps.

## Branch rulesets

Create a ruleset on the default branch (`main`) with:

- Deletion protection enabled.
- Non-fast-forward (force-push) protection enabled.
- Pull request requirement enabled (where the GitHub plan supports enforcement).
- Required status checks listed explicitly for every check that guards merges or auto-merge.
- No bypass actor for Renovate, Dependabot, or other dependency updaters.

If the GitHub plan cannot enforce required status checks (for example, some private repositories), do not enable auto-merge.

## Tag rulesets

Protect release tags (for example, `refs/tags/*` or the repository's version pattern) with:

- Deletion protection enabled.
- Non-fast-forward (force-update) protection enabled.
- Creation restricted to maintainers or the release automation identity when supported.

## Workflow dependency locking

- Always use `.github/workflows/actions.lock` with `gh-actions-lock`.
- In `uses:`, use a version tag only, with no `# vX` comments and no SHA-plus-comment pins.
- Run `gh actions-lock` after every `uses:` change and commit the updated lockfile with the workflow change.
- Run a verification workflow on pull requests that checks `actions.lock` with read-only permissions.
- Pin reusable workflows from other repositories to full commit SHAs and container images to digests, because `actions.lock` does not cover them.
