# Config layout and profiles

Put project tasks in `.mise/tasks/` (see [task layout](../tasks/layout.md)) instead of inline in `.mise/config.toml`. Keep `.mise/config.toml` focused on `[tools]`, `[settings]`, `[env]`, and minimal composition or aliases only. Use a named `.mise/conf.d/<group>.toml` fragment only when the user or project explicitly keeps TOML task groups there.

Use `.mise/config.<env>.toml` for shared profiles. Select the profile with `mise -E <env>` or `MISE_ENV=<env>`. Use `.mise/config.local.toml` or `.mise/config.<env>.local.toml` for machine-specific overrides. Ignore those config files and the corresponding lockfiles, such as `.mise/mise.local.lock`.

When a command might create a config outside `.mise/`, specify the intended file, for example `mise use --path .mise/config.toml`. When reorganizing a project, move existing root config into `.mise/` when the project can use that layout. Before moving config, check which integrations refer to the old path and how the move affects relative paths and lockfiles. After changing config discovery, run `mise config ls` and `mise tasks` from the working directory and with the profile the real command uses.

Use the upstream [config discovery](https://mise.jdx.dev/configuration.html#which-files-count) and [profile precedence](https://mise.jdx.dev/configuration/environments.html#file-names-and-precedence) rules to diagnose overlapping files. If the layout needs a newer mise version, set `min_version` in the shared config.
