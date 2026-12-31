# Task layout and discovery

Prefer file tasks under `.mise/tasks/` for nearly every task, including short one-line commands, so `.mise/config.toml` stays focused on `[tools]`, `[settings]`, `[env]`, and minimal composition or aliases only.
Declare task metadata (such as `description`, `alias`, `depends`, and `env`) with `#MISE` header comments in file tasks.

Start with a flat layout for standalone tasks (for example, `.mise/tasks/test` or `.mise/tasks/setup`).
Group related public tasks in namespaced folders whose paths map to colon-separated CLI names (for example, `.mise/tasks/check/ledger` gives `check:ledger`, `.mise/tasks/format/check` gives `format:check`, and `.mise/tasks/lint/sql` gives `lint:sql`).
Use `.mise/tasks/check/_default` only when the group needs a `check` command of its own.

A task folder groups commands under the same config root. See [monorepo layout](execution.md) for subprojects that own their own mise config.

When you move a task, preserve its CLI name, aliases, arguments, and exit behavior.
Use `mise tasks` and `mise tasks info <task>` after the move to check which definition mise selects.

Use upstream [task overview](https://mise.jdx.dev/tasks/), [TOML tasks](https://mise.jdx.dev/tasks/toml-tasks.html), [file tasks](https://mise.jdx.dev/tasks/file-tasks.html), and [task discovery](https://mise.jdx.dev/tasks/task-discovery.html) for syntax and lookup rules.
