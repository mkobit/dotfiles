# Tools, environments, and hooks

`mise lock` resolves requested tools without installing them and writes the lockfile beside its config file (`.mise/mise.lock` for `.mise/config.toml`, and `.mise/mise.local.lock` for `.mise/config.local.toml`).
`mise install --locked` uses the recorded resolution. A mise lockfile does not replace application lockfiles.
See [development tools](https://mise.jdx.dev/dev-tools/) and [mise lockfiles](https://mise.jdx.dev/dev-tools/mise-lock.html).

Mise exports `[env]` values; `[vars]` are for its templates.
Use `[env]` directives `_.file` and `_.path` for dotenv files and search paths.
Redaction does not make a secret safe to commit.
See [environment variables](https://mise.jdx.dev/environments/) and [settings](https://mise.jdx.dev/configuration/settings.html).

Directory hooks and `[[watch_files]]` require shell activation.
`[[watch_files]]` checks for changes at the prompt. Use `mise watch <task>` for continuous watching.
See [hooks](https://mise.jdx.dev/hooks.html) for events and execution order.
