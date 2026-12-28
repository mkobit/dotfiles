---
name: mise-writing
description: Configure and troubleshoot mise projects, including task layout, execution, and watch mode, tool versions, tool installs in CI, lockfiles, environment overlays, hooks, and monorepos.
---

# Mise writing

Keep project configuration, tasks, profiles, and lockfiles under `.mise/` at each project root. Use another location only if the user, an integration, or the supported mise version requires it. Use `.mise/config.toml` for the shared config.

Move tasks out of `.mise/config.toml` into file tasks under `.mise/tasks/` in nearly every case, including short commands. Keep `.mise/config.toml` focused on `[tools]`, `[settings]`, `[env]`, and minimal composition or aliases only, unless the user asks to keep tasks inline or in `.mise/conf.d/`. Start with a flat layout for standalone tasks and group related public tasks in namespaced folders (such as `.mise/tasks/check/`, `.mise/tasks/format/`, `.mise/tasks/lint/`). Preserve each task's CLI name, aliases, arguments, and behavior when moving it.

Use `[vars]` for values that only mise templates need and `[env]` for variables that commands need. Use the task's `env` property when only that task needs the variable.

- [Config layout and profiles](references/config/layout.md) when you create, move, split, or override config.
- [Tool locks, environment, and hooks](references/config/project.md) when you set up or change tools, install tools in CI, set variables, or configure a hook.
- [Task layout and discovery](references/tasks/layout.md) when you choose how to write, group, or move tasks.
- [Task execution and monorepos](references/tasks/execution.md) when you choose task properties or change execution, watch mode, caching, or cross-project tasks.
