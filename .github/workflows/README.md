# Workflow dependencies

Workflows use full release tags with exact action commits recorded in [actions.lock](actions.lock).
Review workflow and lock changes together.

## Updating dependencies

Install the qualified lock tool once with an authenticated GitHub CLI:

```sh
gh extension install github/gh-actions-lock --pin v0.4.0
```

From the repository root, generate the lock and verify upstream provenance:

```sh
gh actions-lock --migrate-local-actions
gh actions-lock --verify
```

Commit the generated lock and migrated references together.
Regenerating without dependency changes should produce no diff.
The verification workflow independently installs v0.4.0 and uses the standard workflow token with read-only repository permissions.
Its output records `github.workflow_sha` for comparison with runner action-preparation logs before merge.

Dependabot waits 21 days before proposing Actions version updates and maintains matching lock entries.
Security updates are exempt from this cooldown, and manual workflow or lock edits require review regardless of release age.

## Local actions and coverage

`$/.github/actions/setup-mise` resolves from the workflow repository at the workflow commit, independently of checked-out workspace action files.
Migration allows the lock tool to follow its nested remote dependency.
The composite action retains its mise version lookup from the checked-out binary catalog.

`jdx/mise-action` retains SHA `8008c3f4db491fde6fd6d72dc97fbdb752dac949` and is included in lock coverage for both CI and binary upgrades.
No full release tag matches that commit, and switching to an eligible older release would remove an existing cache-hang fix.
Keep this exception until a suitable release satisfies the 21-day version policy.

Reusable workflows from other repositories require separate commit pins, and container images require digest pins because the lock tool does not cover them.
Downloads in shell commands and the separately version-pinned lock-tool bootstrap are outside action lock coverage.
See the [v0.4.0 limitations](https://github.com/github/gh-actions-lock/tree/v0.4.0#limitations) and the [native lockfile contract](https://docs.github.com/en/actions/concepts/security/workflow-dependency-lockfiles).

## Binary tool upgrade PRs

The [binary upgrade workflow](binary-tool-updates.yml) includes the old and new versions in each PR title.
It skips the tools in `renovate_tools` in the update policy, because [Renovate](../../src/renovate/README.md#live-pr-pilot) updates them.
The description includes a table that shows both versions, the target release date in UTC, and the cooldown.
For direct binary updates, the table precedes release notes and comparison links.
The [update policy](../../src/chezmoi/.chezmoidata/bin-updates.toml) defines cooldowns and the mise release series.
Both jobs use `chezmoi data` to read the policy from their checkout.
Before publication, the updater inserts a zero-width space after at signs in text, including encoded at signs, to prevent GitHub mentions.
It uses `%40` for at signs in absolute HTTP and HTTPS URL paths without user information, such as scoped package links.
A later run updates the PR title and description even when the remote catalog content is unchanged.
Generation passes the full release notes to the publisher.
If the sanitized notes exceed GitHub's PR body limit, the publisher keeps the selected release and publishes a preview.
The preview includes a link to the full upstream release notes.
The publisher rejects JSON handoff reports larger than 8 MiB with a transfer error.

The generation job reads release metadata with the read-only workflow token.
It passes only catalog and report data to a fresh publication runner.
The publication job obtains `BIN_UPDATER_TOKEN` from the `binary-updater` environment.
It opens or refreshes PRs. Required builds start automatically and merge is manual.

### Catalog guard

The required check `Validate catalog updates` runs `catalog_guard.py` from the trusted base commit.

* On `renovate/` and `automation/` branches, a changed catalog can have only a new version and its new pins.
* On other branches, a person can also edit metadata and comments, and add or delete a catalog.
  Each changed catalog must stay valid, and a new version needs new pins.
  A person must review these PRs.
  GitHub does not enforce this review, so do not enable auto-merge for them.

### Companion releases

A table below `bin.<tool>` that has a `version` and `releases` is a companion group.
The [OpenShell catalog](../../src/chezmoi/.chezmoidata/bin/openshell.toml) uses one for the MicroVM Gateway and VM driver.
The updater moves the tool and its companions to one release.
Each companion must use the same repository and tag format as its tool.
Each configured asset must be in the release and have a checksum in one of the release checksum manifests.
If not, the updater does not change that catalog and reports a failure.
It does not select an older release.
On updater branches, the [pull request guard](#catalog-guard) and the publisher permit changes only to the versions and checksums of the trusted catalog, and all versions must agree.
`bin-updater-sync` does not support companion releases.

### AI plugin pin updates

The same workflow updates `ai.plugins.*` pins in [the plugin data](../../src/chezmoi/.chezmoidata/ai/plugins), one PR per plugin named `ai-plugin-<name>`.
It skips plugins that have `retired` set or no `version`, and plugins in `renovate_tools`, because [Renovate](../../src/renovate/README.md#catalog-checksums) updates them.
The updater selects the latest mature stable GitHub release, dereferences its tag to a commit, and hashes the `codeload.github.com` archive.
It updates `version`, `ref`, and `sha256`. The updater and publisher preserve the review and release comments.
The publisher accepts only a forward version change with a commit and SHA-256 in those fields.
Cooldowns come from the same update policy, keyed by `ai-plugin-<name>`.

### Claude native updates

Claude keeps its native vendor download URLs.
The updater uses [official GitHub releases](https://github.com/anthropics/claude-code/releases) for release dates and notes, with a five-day minimum age.
It reads all configured platform checksums from the selected version's vendor manifest before it writes the catalog.
The manifest must match the selected version, contain each configured platform, name the `claude` binary, and provide valid SHA256 checksums.
Vendor manifest requests do not receive GitHub credentials.
This validates checksum metadata over HTTPS; it does not verify the manifest's GPG signature.
See [Claude binary integrity](https://code.claude.com/docs/en/setup#binary-integrity-and-code-signing).

### Operate the updater

Keep the `binary-updater` environment restricted to the `main` branch.
Keep `BIN_UPDATER_TOKEN` in that environment only, scoped to this repository with **Contents** and **Pull requests** write access.
Renew the token before it expires.
The branch policy trusts anyone who can merge workflow changes to `main`.
See [GitHub environment controls](https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/manage-environments).

To check publication after a token or workflow change, run **Update binary tools** from `main` for one tool with an eligible update.
Verify that the PR contains only the catalog change, includes both versions and the release notes, and starts CI without manual approval.
Merge the PR manually after review and passing checks.

Keep the retired `upgrade-bin-tools.yml` workflow disabled.
A rerun can use the original workflow revision and its fallback credentials.
See [GitHub workflow reruns](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/re-run-workflows-and-jobs).

If you suspect token disclosure, revoke the token, review related branches and PRs, and install a scoped replacement in the environment.
