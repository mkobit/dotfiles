# Mise configuration

Declare global versions, hooks, and settings in `.chezmoidata/bin/mise.toml`. The init template activates tools under `[data.local.mise.global_tools.<tool>]` with `installation_method = "mise"`. Run `chezmoi init` when changing the activation.

Chezmoi owns the mise version. `~/.local/lib/mise-self-update-instructions.toml` and `self_update.api_url` stop `mise self-update`; do not work around them.

The global lockfile is local and ignored. Script `06` installs global tools unlocked and regenerates that lock before script `07`. Mise merges global settings into repo installs, so keep script `07` locked.
If you regenerate the global lock manually, apply the global config first and use `MISE_LOCKED=0 mise -C <destination> lock --global`. From the repo root, the project config can claim tools and omit them from the global lock.
