# Task execution

Check the public arguments with `mise run <task> --help` before moving a task. Preserve names, defaults, and exit behavior unless the user requests a change.
Use `usage` in TOML or `#USAGE` in file tasks for declarative arguments.
See [task arguments](https://mise.jdx.dev/tasks/task-arguments.html).

Sibling `depends` entries can run in parallel; declare a dependency chain when order matters.
Use `depends_post` for cleanup after a task finishes. `wait_for` sets order only for tasks already scheduled.
Use `mise tasks deps <task>` to inspect the graph. See [task architecture](https://mise.jdx.dev/tasks/architecture.html).

Check [cache keys and environment inputs](https://mise.jdx.dev/tasks/caching.html) for the installed mise version before adding a cache.
Use references such as `//services/api:check` for cross-project dependencies.
Check version support for `monorepo_root` and `config_roots` before using [monorepo discovery](https://mise.jdx.dev/tasks/monorepo.html).
