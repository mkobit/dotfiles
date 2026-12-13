# Configuration discovery and precedence

In one project directory, precedence increases from flat fragments in `.mise/conf.d/` in alphabetical order, to bundle folders in `.mise/conf.d/<bundle>/mise.toml` in alphabetical order, to `.mise/config.toml`, to `.mise/config.<env>.toml`, to `.mise/config.local.toml`, to `.mise/config.<env>.local.toml`.
Root `mise.toml` and `mise.local.toml` outrank their `.mise/` counterparts, so avoid mixing root and `.mise/` files.
Use hyphens in fragment names because mise can read dots as environment suffixes.
A bundle at `.mise/conf.d/<bundle>/mise.toml` has its own task scope. Mise does not search recursively for arbitrary configuration files inside it.

Select a profile such as `.mise/config.ci.toml` with `MISE_ENV=ci` or `mise -E ci`.
Use `.mise/config.local.toml` (or `.mise/config.<env>.local.toml`) for ignored machine overrides, and add `.mise/config.local.toml`, `.mise/config.*.local.toml`, and `.mise/mise.local.lock` to `.gitignore`.
Pass `--path` when a CLI command might otherwise create a root file, for example `mise use --path .mise/config.toml`.

Before moving files from root `mise.toml` to `.mise/`, check integrations that name the old path, relative paths in the files, and the selected lockfile (`.mise/mise.lock`).
If a layout needs a newer release, set top-level `min_version` to the required version.
See [configuration discovery](https://mise.jdx.dev/configuration.html#which-files-count) and [environment precedence](https://mise.jdx.dev/configuration/environments.html#file-names-and-precedence).
