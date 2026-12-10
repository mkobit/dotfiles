---
name: mise-writing
description: Configure and troubleshoot mise projects, including task layout and execution, tool versions, lockfiles, environment overlays, hooks, and monorepos.
---

# Mise writing

For a new layout, use `.mise/config.toml` for shared settings, `.mise/conf.d/<group>.toml` for groups of short tasks, and `.mise/tasks/` for file tasks.
When changing discovery, use `mise config ls` and `mise tasks` with the same working directory and profile as the real command.

- [Configuration discovery and precedence](references/config/layout.md)
- [Tools, lockfiles, environments, and hooks](references/config/project.md)
- [Task names and discovery](references/tasks/layout.md)
- [Arguments, dependencies, caching, and monorepos](references/tasks/execution.md)
