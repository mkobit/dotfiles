# Task layout and discovery

Add another folder level only when users need a narrower namespace. For example, `.mise/tasks/check/api.sh` gives users `check:api`. Use `.mise/tasks/check/_default` only when the group needs a `check` command of its own.

A task folder groups commands under the same config root. See [monorepo layout](execution.md) for subprojects that own their own mise config.

When you move a task, preserve the name and aliases. Use `mise tasks info <task>` after the move to check which definition mise selects.

Use upstream [task overview](https://mise.jdx.dev/tasks/), [TOML tasks](https://mise.jdx.dev/tasks/toml-tasks.html), [file tasks](https://mise.jdx.dev/tasks/file-tasks.html), and [task discovery](https://mise.jdx.dev/tasks/task-discovery.html) for syntax and lookup rules.
