# Task execution and monorepos

Before and after moving or rewriting a task, check its argument declaration and preserve its arguments, defaults, and exit behavior unless the user requests a change. Use `mise run <task> --help` only if the task can show help without doing its work. Verify the task with a safe representative invocation.

Use `depends` to schedule required tasks. If two steps must run in order, make the second depend on the first. A list of sibling dependencies permits parallel runs. Use `wait_for` to order tasks that are already scheduled and `depends_post` for cleanup that must follow a task. Check the graph with `mise tasks deps <task>`.

Use `mise watch <task>` to rerun a task as files change. Set `sources` to the inputs that should trigger the task, and check the sources of its dependencies too. Keep generated outputs outside the watched inputs. Check caching separately when the task also declares outputs.

Use `.mise/config.toml` at the repository root and in each subproject that owns its own config. Use [native monorepo mode](https://mise.jdx.dev/tasks/monorepo.html#explicit-config-roots) when you need to address tasks across config roots, for example `//services/api:check`. Set `monorepo_root = true` in the root config and list the project directories in `[monorepo].config_roots`. Check that the supported mise version accepts the layout before you migrate.

## Common task properties

The examples show TOML values.
File tasks use the same property names in `#MISE` header comments (see [file tasks](https://mise.jdx.dev/tasks/file-tasks.html)).
Each property links to its accepted forms and defaults in the full [task property reference](https://mise.jdx.dev/tasks/task-configuration.html#task-properties).

| Property | Use | Example value |
| --- | --- | --- |
| [`run`](https://mise.jdx.dev/tasks/task-configuration.html#run) | Run an inline command. A list runs steps in order. | `["npm run build", "npm test"]` |
| [`file`](https://mise.jdx.dev/tasks/task-configuration.html#file) | Run a script file. | `"scripts/check.sh"` |
| [`dir`](https://mise.jdx.dev/tasks/task-configuration.html#dir) | Set the working directory. | `"packages/api"` |
| [`description`](https://mise.jdx.dev/tasks/task-configuration.html#description) | Describe the task in the task list and help. | `"Check the API"` |
| [`alias`](https://mise.jdx.dev/tasks/task-configuration.html#alias) | Give the task another name. | `["lint"]` |
| [`usage`](https://mise.jdx.dev/tasks/task-configuration.html#usage) | Declare arguments and flags. | `'arg "<target>"'` |
| [`env`](https://mise.jdx.dev/tasks/task-configuration.html#env) | Set environment variables for the task. | `{ CI = "true" }` |
| [`tools`](https://mise.jdx.dev/tasks/task-configuration.html#tools) | Select tools for the task. | `{ node = "24" }` |
| [`depends`](https://mise.jdx.dev/tasks/task-configuration.html#depends) | Schedule a required task before this one. | `["build"]` |
| [`wait_for`](https://mise.jdx.dev/tasks/task-configuration.html#wait-for) | Wait for a task only if it is already scheduled. | `["build"]` |
| [`depends_post`](https://mise.jdx.dev/tasks/task-configuration.html#depends-post) | Schedule a task after this one finishes. | `["cleanup"]` |
| [`sources`](https://mise.jdx.dev/tasks/task-configuration.html#sources) | Declare input paths or globs for watch mode and freshness checks. | `["src/**/*.ts"]` |
| [`outputs`](https://mise.jdx.dev/tasks/task-configuration.html#outputs) | Declare the files the task generates. | `["dist/index.js"]` |
| [`extends`](https://mise.jdx.dev/tasks/task-configuration.html#extends) | Inherit properties from a named task template. | `"node:check"` |

For complete examples, see [running tasks](https://mise.jdx.dev/tasks/running-tasks.html), [task arguments](https://mise.jdx.dev/tasks/task-arguments.html), [dependencies and execution order](https://mise.jdx.dev/tasks/architecture.html), [the watch command](https://mise.jdx.dev/cli/watch.html), [task caching](https://mise.jdx.dev/tasks/caching.html), and [task templates](https://mise.jdx.dev/tasks/templates.html).

For editor validation, use the upstream [mise config schema](https://mise.jdx.dev/schema/mise.json) or the [included task file schema](https://mise.jdx.dev/schema/mise-task.json). If the project pins mise, check version-sensitive fields and examples in the [upstream source](https://github.com/jdx/mise) at that release. Run `mise tasks validate` when the supported version provides it.

Use the [task overview](https://mise.jdx.dev/tasks/) to find specialist features such as the built-in shell, matrix runs, remote execution and caching, project dependencies, and OpenTelemetry. Check their version requirements and experimental status before using them.
