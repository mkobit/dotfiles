# Task execution and monorepos

Before and after moving or rewriting a task, check its argument declaration and preserve its arguments, defaults, and exit behavior unless the user requests a change. Use `mise run <task> --help` only if the task can show help without doing its work. Verify the task with a safe representative invocation.

Use `depends` to schedule required tasks. If two steps must run in order, make the second depend on the first. A list of sibling dependencies permits parallel runs. Use `wait_for` to order tasks that are already scheduled and `depends_post` for cleanup that must follow a task. Check the graph with `mise tasks deps <task>`.

Use `mise watch <task>` to rerun a task as files change. Set `sources` to the inputs that should trigger the task, and check the sources of its dependencies too. Keep generated outputs outside the watched inputs. Check caching separately when the task also declares outputs.

Use `.mise/config.toml` at the repository root and in each subproject that owns its own config. Use [native monorepo mode](https://mise.jdx.dev/tasks/monorepo.html#explicit-config-roots) when you need to address tasks across config roots, for example `//services/api:check`. Set `monorepo_root = true` in the root config and list the project directories in `[monorepo].config_roots`. Check that the supported mise version accepts the layout before you migrate.

## Common task properties

Use this table to find the relevant upstream docs. See the full [task property reference](https://mise.jdx.dev/tasks/task-configuration.html#task-properties) for accepted values, defaults, and other fields.

| When you need to | Start with | Upstream reference |
| --- | --- | --- |
| Choose what runs or where it runs | `run`, `file`, `dir` | [Command properties](https://mise.jdx.dev/tasks/task-configuration.html#command), [running tasks](https://mise.jdx.dev/tasks/running-tasks.html) |
| Set the public interface | `description`, `alias`, `usage` | [Description and visibility](https://mise.jdx.dev/tasks/task-configuration.html#description-and-visibility), [task arguments](https://mise.jdx.dev/tasks/task-arguments.html) |
| Set variables or tools for one task | `env`, `tools` | [Environment and tools](https://mise.jdx.dev/tasks/task-configuration.html#environment-and-tools) |
| Schedule or order work | `depends`, `wait_for`, `depends_post` | [Dependencies and execution order](https://mise.jdx.dev/tasks/architecture.html) |
| Watch inputs or skip work when outputs are current | `sources`, `outputs` | [Watch command](https://mise.jdx.dev/cli/watch.html), [task caching](https://mise.jdx.dev/tasks/caching.html) |
| Share a task definition | `extends` | [Task templates](https://mise.jdx.dev/tasks/templates.html) |

For editor validation, use the upstream [mise config schema](https://mise.jdx.dev/schema/mise.json) or the [included task file schema](https://mise.jdx.dev/schema/mise-task.json). If the project pins mise, check version-sensitive fields and examples in the [upstream source](https://github.com/jdx/mise) at that release. Run `mise tasks validate` when the supported version provides it.

Use the [task overview](https://mise.jdx.dev/tasks/) to find specialist features such as the built-in shell, matrix runs, remote execution and caching, project dependencies, and OpenTelemetry. Check their version requirements and experimental status before using them.
