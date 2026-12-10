# Configuration discovery and precedence

In one project directory, precedence increases from flat fragments in alphabetical order, to folder fragments in alphabetical order, to `.mise/config.toml`, to root `mise.toml`.
Use hyphens in fragment names because mise can read dots as environment suffixes.
A bundle at `.mise/conf.d/<bundle>/mise.toml` has its own task scope. Mise does not search recursively for arbitrary configuration files inside it.

Select a profile such as `.mise/config.ci.toml` with `MISE_ENV=ci` or `mise -E ci`.
Use root `mise.local.toml` for ignored machine overrides.
Use an explicit path if a command must write to a particular file, for example `mise use --path .mise/config.toml`.

Before moving files, check integrations that name the old path, relative paths in the files, and the selected lockfile.
If a layout needs a newer release, set top-level `min_version` to the required version.
See [configuration discovery](https://mise.jdx.dev/configuration.html#which-files-count) and [environment precedence](https://mise.jdx.dev/configuration/environments.html#file-names-and-precedence).
