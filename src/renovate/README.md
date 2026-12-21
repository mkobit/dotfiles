# Renovate image

Build from the repository root with `docker build -f src/renovate/Dockerfile .`.
Use the published image digest when you deploy it. Auto-merge defaults to off.

The image installs locked, wheel-only dependencies and keeps the updater and its
Python runtime under root-owned `/opt/bin-updater`. The CI lock freshness check
runs independently of the image build.

Set `BIN_UPDATER_TRUSTED_MAIN` to the full commit ID of `main` from the trusted
runner before Renovate can edit the checkout. Keep that value under runner
control. Run `/opt/bin-updater/bin-updater-sync --file <catalog-path>` from the
repository root after the version edit. The helper uses anonymous HTTP requests.
Claude uses the asset's HTTP `Last-Modified` date because its binaries come from
the vendor rather than GitHub release assets.

The PR check starts enforcing the trusted catalog diff after the validator lands
on `main`. It checks pin structure and diff scope. The sync command checks the
downloaded bytes and cooldown. Chafa uses a different download host. OpenShell
has multiple version fields. Neither catalog has a Renovate annotation.
