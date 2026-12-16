# Tool locks, environment, and hooks

Enforce [mise lockfiles](https://mise.jdx.dev/dev-tools/mise-lock.html) unless the user opts out. Commit `.mise/mise.lock` with `.mise/config.toml`, and set `locked = true` under `[settings]` in the shared config. Run `mise lock` when you add or change tools. Use `mise install --locked` in CI and setup scripts.

Use the upstream references for [config variables](https://mise.jdx.dev/configuration/vars.html), [environment variables](https://mise.jdx.dev/environments/), and the [task `env` property](https://mise.jdx.dev/tasks/task-configuration.html#env). Keep secret values out of committed config, including values marked for redaction.

Use the [hooks reference](https://mise.jdx.dev/hooks.html) when choosing an event. Verify directory hooks and `[[watch_files]]` in an activated shell. For continuous task reruns, see [task execution](../tasks/execution.md).
