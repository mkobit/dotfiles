# Renovate image

Build from the repository root with
`docker buildx build --policy strict=true --load -f src/renovate/Dockerfile .`.
Use the published image digest when you deploy it. Auto-merge defaults to off.

The image installs locked, wheel-only dependencies and keeps the updater and its
Python runtime under root-owned `/opt/bin-updater`. The CI lock freshness check
runs independently of the image build.

Set `BIN_UPDATER_TRUSTED_MAIN` to the full commit ID of `main` from the trusted
runner before Renovate can edit the checkout. Keep that value under runner
control. Run `/opt/bin-updater/bin-updater-sync --file <catalog-path>` from the
repository root after the version edit. The pilot passes its read-only Actions
token in the helper environment. The helper uses it for GitHub API metadata
requests. Redirects and asset downloads use no credentials. Keep any live
Renovate token out of the helper environment.
Claude uses the asset's HTTP `Last-Modified` date because its binaries come from
the vendor rather than GitHub release assets.

The PR check starts enforcing the trusted catalog diff after the validator lands
on `main`. It checks pin structure and diff scope. The sync command checks the
downloaded bytes and cooldown. Chafa uses a different download host. OpenShell
has multiple version fields. Neither catalog has a Renovate annotation.

## Hosted dry-run pilot

The [Renovate dry run workflow](../../.github/workflows/renovate-dry-run.yml)
runs on `mkobit/dotfiles` at `refs/heads/main`. It runs daily at 13:41 UTC
and supports manual dispatch. The job stays skipped until the repository
variable `RENOVATE_DRY_RUN_ENABLED` is set to `true`.

Before enabling the pilot, complete these steps in order.

1. Create the `renovate` GitHub environment and restrict deployments to the
   `main` branch. The workflow uses the built-in token with read access to contents and pull requests.
2. Set the repository variable `RENOVATE_DRY_RUN_ENABLED` to `true`. Dispatch
   **Renovate dry run** from `main`. If the branch advances while the job is
   queued, dispatch a new run from `main`.

The workflow builds the image from its trusted checkout and runs it by its local
image ID. The Dockerfile pins each base image by release version and digest.
The Buildx policy requires an exact release tag and an immutable digest.
The runner discards the local image when the job ends. GitHub Actions caches
the build layers without publishing an image.

The runner supplies the event commit ID to the helper. Renovate clones the
target repository separately. The helper stops if its clone cannot resolve the
runner's commit. The runner mounts the global config from its trusted checkout
read-only and starts Renovate with `--dry-run=full --automerge=false`.

In a diagnostic dry run, verify extraction and lookup for uv, Docker images, mise
global tools, the `agy`, `codex`, `fzf`, and Claude catalogs, and the egm
plugin. Compare detected releases and any age-based filtering with the
[update policy](../chezmoi/.chezmoidata/bin-updates.toml) and
[repository rules](../../.github/renovate.json). Check the configured mise release
series and the 14-day uv and 14- or 21-day Docker cooldowns. A dependency
can have no eligible newer release. Record the extraction and lookup evidence
for it when that happens.

Check that Renovate logs its proposed operations and that the run creates no
branches, pull requests, or issues. Full dry run does not prove that
post-upgrade commands regenerate the expected files. Clear
`RENOVATE_DRY_RUN_ENABLED` to skip future jobs.

See [GitHub environment controls](https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/manage-environments)
and [Renovate dry-run modes](https://docs.renovatebot.com/self-hosted-configuration/#dryrun).
