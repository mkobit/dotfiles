---
name: mise-writing
description: Configure and troubleshoot mise projects, including task layout and execution, tool versions, lockfiles, environment overlays, hooks, and monorepos.
---

# Mise writing

Default to the `.mise/` directory convention for project configuration, environment profiles, local overrides, lockfiles, and tasks:

- `.mise/config.toml` for shared settings and tools (with `.mise/mise.lock`)
- `.mise/config.<env>.toml` for environment profiles
- `.mise/config.local.toml` and `.mise/config.<env>.local.toml` for ignored local overrides (with `.mise/mise.local.lock`)
- `.mise/conf.d/<group>.toml` for groups of short tasks, and `.mise/tasks/` for file tasks

Keep new files under `.mise/`. When you organize or refactor a project, suggest moving root `mise.toml` layouts to `.mise/` unless the user or an external tool requires a root file.
Enforce `mise.lock` by default unless the user opts out: commit `.mise/mise.lock` alongside `.mise/config.toml` and set `locked = true` under `[settings]` in `.mise/config.toml`.
Run `mise lock` whenever you add or change tools, and use `mise install --locked` in CI and setup.
When changing discovery, use `mise config ls` and `mise tasks` with the same working directory and profile as the real command.

- [Configuration discovery and precedence](references/config/layout.md) when you set up, split, override, or move config files
- [Tools, lockfiles, environments, and hooks](references/config/project.md) when you manage tools, lockfiles, `[env]`, `[vars]`, or hooks
- [Task names and discovery](references/tasks/layout.md) when you add, rename, or structure tasks
- [Arguments, dependencies, caching, and monorepos](references/tasks/execution.md) when you configure task arguments, dependencies, caching, or monorepos
