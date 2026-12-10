---
name: mise-writing
description: Configure and troubleshoot mise projects, including task layout and execution, tool versions, lockfiles, environment overlays, hooks, and monorepos.
---

# Mise writing

For new layouts and migrations, consider `.mise/config.toml` for shared settings and `.mise/conf.d/<group>.toml` for groups of short tasks.
An executable file in `.mise/tasks/<group>/<task>` can make branching, loops, and cleanup easier to read and maintain.
Preserve task names and arguments during a move unless the user requests an interface change.

References:

- [Task layout](references/tasks/layout.md) for TOML tasks, file tasks, names, and discovery.
- [Task execution](references/tasks/execution.md) for arguments, dependencies, caching, and monorepos.
- [Configuration layout](references/config/layout.md) for fragments, precedence, environment overlays, and migration.
- [Project configuration](references/config/project.md) for tools, environment variables, settings, hooks, and watchers.

After a layout change, check loaded files with `mise config ls` and task names with `mise tasks` from the project root.
Check tool versions with `mise ls` and environment values with `mise env`.
Use `mise doctor` to diagnose setup problems.
