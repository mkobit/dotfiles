# Tool locks, environment, and hooks

Enforce [mise lockfiles](https://mise.jdx.dev/dev-tools/mise-lock.html) unless the user opts out. Commit `.mise/mise.lock` with `.mise/config.toml`, and set `locked = true` under `[settings]` in the shared config. Run `mise lock` when you add or change tools. Use `mise install --locked` in CI and setup scripts.

## Tools in CI

Pin each tool only in `.mise/config.toml`, and install it in CI from there. A second pin in `setup-bun`, `setup-node`, `.nvmrc`, or the `packageManager` or `engines` field of `package.json` drifts. Copy this step into each repository. Do not make a shared action:

```yaml
- name: Install Bun
  uses: jdx/mise-action@v5.4.0
  with:
    version: v2026.11.15
    install_args: bun
```

Update both versions to releases that satisfy the release age rule of the repository. The action adds `--locked` when it finds a lockfile. `install_args` limits only the install of the action. A later `mise run` can install the other tools, unless you set `MISE_ENABLE_TOOLS` for the job.

## Environment and hooks

Use the upstream references for [config variables](https://mise.jdx.dev/configuration/vars.html), [environment variables](https://mise.jdx.dev/environments/), and the [task `env` property](https://mise.jdx.dev/tasks/task-configuration.html#env). Keep secret values out of committed config, including values marked for redaction.

Use the [hooks reference](https://mise.jdx.dev/hooks.html) when choosing an event. Verify directory hooks and `[[watch_files]]` in an activated shell. For continuous task reruns, see [task execution](../tasks/execution.md).
