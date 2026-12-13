# Task names and discovery

A fragment name does not set a task name. Set a name such as `[tasks."check:format"]` in the TOML.
Mise uses colons in file task names: `.mise/tasks/check/api.sh` becomes `check:api`, and `.mise/tasks/check/_default` becomes `check`.
Use a shebang and the executable bit on POSIX systems. Use `#MISE` for file task metadata.

`task_config.includes` replaces the default task directories for its config root.
A bundle under `.mise/conf.d/<bundle>/` has a separate task root.
A same-name TOML task with a command can override a file task. Use `mise tasks info <task>` to check which definition mise selected.

See [TOML tasks](https://mise.jdx.dev/tasks/toml-tasks.html), [file tasks](https://mise.jdx.dev/tasks/file-tasks.html), and [task discovery](https://mise.jdx.dev/tasks/task-discovery.html).
