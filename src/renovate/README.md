# Renovate pilots

## Pilot configuration

Both pilots use the [repository configuration](../../.github/renovate.json) for dependency extraction and release policy.
Each pilot also loads a checked-in global configuration that controls what Renovate can do with its token.
The dry run uses [config.ts](config.ts) to force dry-run mode and allow the catalog helper with a read-only token.
The live pilot uses [config-live.json](config-live.json) to restrict publication to the uv runtime pins, the SBX kits, the Beads pin, the Python, Bun, and Node.js runtimes, Ollama, some binary catalogs, the AI plugin pins, and the Python dependencies, and to allow no post-upgrade commands.
Keep these two global configurations separate so a change to the dry-run helper or its command allowlist cannot grant that helper access to the live token.

## Dry-run image

Build the image from the repository root with `docker buildx build --policy strict=true --load -f src/renovate/Dockerfile .`.
Use the published image digest when you deploy the image.
Auto-merge defaults to off.

The image installs locked, wheel-only dependencies and keeps the updater and its Python runtime under root-owned `/opt/bin-updater`.
The CI lock freshness check runs independently of the image build.

Set `BIN_UPDATER_TRUSTED_MAIN` to the full commit ID of `main` from the trusted runner before Renovate can edit the checkout.
Keep that value under runner control.
Run `/opt/bin-updater/bin-updater-sync --file <catalog-path>` from the repository root after the version edit.
The dry-run pilot passes its read-only Actions token to the helper for GitHub API metadata requests.
Redirects and asset downloads use no credentials.
Keep the live Renovate token out of the helper environment.
Claude uses the asset's HTTP `Last-Modified` date because its binaries come from the vendor.

The PR check starts enforcing the trusted catalog diff after the validator lands on `main`.
It checks pin structure and diff scope.
The sync command checks the downloaded bytes and cooldown.
Chafa uses a different download host.
OpenShell has multiple version fields.
These two catalogs have no Renovate annotation.

## Hosted dry-run pilot

The [Renovate dry run workflow](../../.github/workflows/renovate-dry-run.yml) runs on `mkobit/dotfiles` at `refs/heads/main`.
It runs daily at 13:41 UTC and supports manual dispatch.
The job stays skipped until the repository variable `RENOVATE_DRY_RUN_ENABLED` is set to `true`.

Before enabling the pilot, complete these steps in order.

1. Create the `renovate` GitHub environment and restrict deployments to the `main` branch.
   The workflow uses the built-in token with read access to contents and pull requests.
2. Set the repository variable `RENOVATE_DRY_RUN_ENABLED` to `true`.
   Dispatch **Renovate dry run** from `main`.
   If the branch advances while the job is queued, dispatch a new run from `main`.

The workflow builds the image from its trusted checkout and runs it by its local image ID.
The Dockerfile pins each base image by release version and digest.
The Buildx policy requires an exact release tag and an immutable digest.
The runner discards the local image when the job ends.
GitHub Actions caches the build layers without publishing an image.

The runner supplies the event commit ID to the helper.
Renovate clones the target repository separately.
The helper stops if its clone cannot resolve the runner's commit.
The runner mounts the global config from its trusted checkout read-only and starts Renovate with `--dry-run=full --automerge=false`.

In a diagnostic dry run, verify extraction and lookup for uv, Docker images, mise global tools, the `agy`, `codex`, `fzf`, and Claude catalogs, and the egm plugin.
Compare detected releases and age filters with the [update policy](../chezmoi/.chezmoidata/bin-updates.toml) and the [repository configuration](../../.github/renovate.json).
Check the configured mise release series and the 21-day uv and Docker cooldowns.
A dependency can have no eligible newer release.
Record the extraction and lookup evidence for it when that happens.

Check that Renovate logs its proposed operations and that the run creates no branches, pull requests, or issues.
Full dry run does not prove that post-upgrade commands regenerate the expected files.
Clear `RENOVATE_DRY_RUN_ENABLED` to skip future jobs.

See [GitHub environment controls](https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/manage-environments) and [Renovate dry-run modes](https://docs.renovatebot.com/self-hosted-configuration/#dryrun).

## Live PR pilot

The [Renovate live pilot](../../.github/workflows/renovate-live.yml) runs daily at 14:23 UTC.
It opens new PRs on Tuesdays only, except for SBX, which can get a PR each day.
On the other days it does not change the open PRs of the other groups.
A PR with a merge conflict waits until Tuesday or a manual run.
You can also dispatch it from `main`; a manual run opens and updates PRs for all groups.
It can have 18 open PRs with the `dependencies` label.
This limit does not stop the SBX PR.
Keep the PR limits and the schedule out of `force` in the live config, because a forced value wins over a package rule.
It groups the uv runtime pins and refreshes the mise lock.
Python, Bun, and Node.js share one PR, `language runtimes`.
Their annotations in `mise_global_tools.toml` keep each one in its release series: Python 3.14, Bun 1, and Node.js 22.
Ollama gets its own PR.
The Beads PR updates the project pin, the mise lock, and the [kit catalog](../chezmoi/dot_local/share/sbx-kits/beads/beads.toml).
See [SBX kits](#sbx-kits) for the other kit pins.
See [Catalog checksums](#catalog-checksums) for the binary catalogs and [Python dependencies](#python-dependencies) for `uv.lock`.
Both Renovate auto-merge settings are off.
The App has read-only access to commit statuses, so the live config suppresses Renovate's own status reports.
The release age filters and the repository's required CI checks still apply.
The dry run and the binary updater stay active during this pilot.
Dependabot updates GitHub Actions and the OpenShell Docker image only.
The binary updater skips the catalogs in `renovate_tools` in the [update policy](../chezmoi/.chezmoidata/bin-updates.toml), so each catalog has one updater.
It also skips the catalogs in `manual_tools`, which you update by hand.

The existing `renovate` environment permits only `main`.
Before the first run, install a dedicated GitHub App on `mkobit/dotfiles` only.
Give it Contents and Pull requests write access, and Checks and Commit statuses read access.
Give it no Workflows write access or ruleset bypass.
In that environment, set `RENOVATE_APP_CLIENT_ID` as a variable and `RENOVATE_APP_PRIVATE_KEY` as a secret.
Get approval before provisioning or changing these settings.

The workflow pulls the upstream Renovate image by digest and uses its mise lock support.
The workflow disables GitHub Actions cache access and loads no artifacts from other workflows.
GitHub locks the checkout and token actions to the commits in [actions.lock](../../.github/workflows/actions.lock).
The workflow requests a repository-scoped token after checkout, image download, and the current-main check.

To verify the pilot, confirm that the run opens at most one PR for each group under `renovate/pilot-`.
Check that the dedicated App is the author and that the PR has the `dependencies` label and no auto-merge request.
Check that the uv PR changes only the uv pin in `.mise/config.toml`, the uv pin in `src/chezmoi/.chezmoidata/mise_global_tools.toml`, the uv pin in `.sbx/kit/Dockerfile`, and the uv entries in `.mise/mise.lock`.
Check that all three pins and the lock use the same version, that the lock contains entries for all seven platforms, and that the required CI checks run.
Check that the binary catalog PRs change only versions and checksums in `src/chezmoi/.chezmoidata/bin/` or the kit catalogs.
Check that each plugin PR changes only `version`, `ref`, and `sha256`.
Check that the Beads PR changes only the Beads pin in `.mise/config.toml` and its entries in `.mise/mise.lock` and the kit catalog. Compare both Linux checksums with the lock.
These checks are part of the pilot review.
A successful run with no eligible update does not verify PR publication.
To pause the pilot, disable the live workflow in GitHub Actions.

### SBX kits

Each build can read files only in its kit directory.
The [project kit](../../.sbx/kit/Dockerfile) uses the same uv and Python versions as the global tools catalog.
Renovate updates each pair in the same PR.
The project and personal base kits share the npm mise and chezmoi pins.
The npm release must be at least 21 days old. The host mise catalog uses GitHub releases and keeps its 14-day limit.

All five kits pull Debian from `public.ecr.aws`. Renovate uses the [Docker Hub push date](https://docs.renovatebot.com/modules/datasource/docker/) for the exact `library/debian:bookworm-slim` tag, and each new push of that tag starts the 21 days again.
Dependabot keeps the OpenShell Dockerfile.
For Chrome headless shell, Renovate uses the [Linux stable release dates](https://developer.chrome.com/docs/web-platform/versionhistory/guide).
Before merge, check that [Chrome for Testing](https://googlechromelabs.github.io/chrome-for-testing/) has the Linux archive for the new version.
This kit has no archive checksum.

The Beads and [Dolt](../chezmoi/dot_local/share/sbx-kits/dolt/dolt.toml) kits each copy a catalog into the build stage.
The [checksum jobs](#catalog-checksums) verify both Linux archives and commit the checksums to the version PR.
The daily binary updater reads only the host catalogs.
Run `sbx kit validate` on each changed kit before you merge. CI does not build the kits.

### Python dependencies

Renovate updates the direct dependencies of the uv workspace in three groups: linters (`ruff` and `ty`), pytest, and all others.
A major version gets its own PR.
Each PR changes only `uv.lock` when the ranges in `pyproject.toml` permit the new version.
Renovate runs `uv lock` in the Renovate image with its system Python.
`UV_NO_BUILD` stops builds of source packages, and `UV_PYTHON_DOWNLOADS` stops Python downloads.

The 21-day cooldown applies to direct dependencies.
`uv lock` keeps the locked version of an indirect dependency unless the update needs a newer one, and that version can be less than 21 days old.
Do not set `UV_EXCLUDE_NEWER` in the live config: uv writes it to `uv.lock`, and then the lock check in CI fails.
Look at the changes to indirect dependencies before you merge.

### Catalog checksums

`agy`, `claude`, `codex`, `mise`, `pi`, and `sbx` each get their own PR.
The other catalogs are in two groups:

- `simple command-line tools`: tools that can use auto-merge later. Auto-merge is off now.
- `other command-line tools`: tools that a person always merges, for example because they run in the shell startup or in CI.

A major version gets its own PR.
The cooldown is 21 days unless a rule in [config-live.json](config-live.json) sets a different one.
The checksum job uses the cooldown in the update policy, so keep the two values equal.

Each AI plugin pin also gets its own PR, and a person always merges it.
For a plugin, the checksum jobs set the commit in `ref` and the archive checksum together with the version.
They do not change the review comments, so a comment can name an older version than the pin.
Before you merge, compare the old and new `ref` in the plugin repository, because agents run this content.
If the branch already has a commit for the same version, the checksum job accepts no other commit.
This stops a moved upstream tag from changing a PR after its review.
A Renovate rebase removes the old commit from the branch, so look at `ref` again after a rebase.
The tags of the chezmoi and Obsidian plugins have no `v` prefix, so their catalogs set `tag_format`.
The chezmoi plugin uses a pinned commit until its first release.

Renovate changes only the version in a catalog. Three jobs keep the write token away from downloaded files:

1. `publish` runs Renovate with the App token. It opens the PR with the new version.
2. `checksums` has read access only. For each catalog or plugin pin on a `renovate/pilot-` branch, it puts the new version in the catalog from trusted `main`, checks the release age, downloads each platform file, and calculates the checksums.
3. `publish-checksums` has an App token with only Contents write access. It downloads no release files. It accepts only a new version with its checksums and plugin commit, and commits the catalog to the same branch.

If a release has a checksum file, that file must name each download and have the same checksum.
Tools in `unpacked_checksum_tools` in the update policy are the only exception, because their checksum file is for the unpacked binary.
If the GitHub API gives a digest for a file, the download must match it. The exception tools must have a digest.

If the second or third job fails, the PR keeps the old checksums and the **Validate catalog updates** check fails. Do not merge a PR with that failure. Dispatch the live pilot again after you fix the cause.

To move another catalog to Renovate, add its path and rule to [config-live.json](config-live.json) and its name to `renovate_tools` in the same PR.
