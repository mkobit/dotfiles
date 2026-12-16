# Task execution and monorepos

Before and after moving or rewriting a task, check `mise run <task> --help` and run a representative invocation. Preserve its arguments, defaults, and exit behavior unless the user requests a change. Use [task arguments](https://mise.jdx.dev/tasks/task-arguments.html) for the declaration syntax and the [task configuration reference](https://mise.jdx.dev/tasks/task-configuration.html#task-properties) for the full list of properties.

Use `depends` to schedule required tasks. If two steps must run in order, make the second depend on the first. A list of sibling dependencies permits parallel runs. Use `wait_for` to order tasks that are already scheduled and `depends_post` for cleanup that must follow a task. Check the graph with `mise tasks deps <task>` and see upstream [execution order](https://mise.jdx.dev/tasks/architecture.html).

Use [`mise watch <task>`](https://mise.jdx.dev/cli/watch.html) to rerun a task as files change. Set `sources` to the inputs that should trigger the task, and check the sources of its dependencies too. Keep generated outputs outside the watched inputs. Check [caching](https://mise.jdx.dev/tasks/caching.html) separately when the task also declares outputs.

Use `.mise/config.toml` at the repository root and in each subproject that owns its own config. Use [native monorepo mode](https://mise.jdx.dev/tasks/monorepo.html#explicit-config-roots) when you need to address tasks across config roots, for example `//services/api:check`. Set `monorepo_root = true` in the root config and list the project directories in `[monorepo].config_roots`. Check that the supported mise version accepts the layout before you migrate.
