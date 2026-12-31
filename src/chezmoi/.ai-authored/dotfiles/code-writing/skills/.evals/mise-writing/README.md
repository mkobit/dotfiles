# Mise writing evals

These portable cases apply the `mise-writing` skill to synthetic projects. See [Run a skill eval](../../../../../../../../../../../docs/evals/run-skill-eval.md) to stage and run them.

| Case | What the checks cover |
| --- | --- |
| [Split root tasks](split-root-tasks/case.toml) | Moves two task groups to `.mise/conf.d/`. Keeps their names and commands, and keeps the shared setting in `.mise/config.toml`. Mise loads the files, runs both tasks, and has the shared value in a guest with no network. |
| [Add missing lockfile](add-missing-lockfile/case.toml) | Produces `.mise/mise.lock` with the published checksum of an existing tool. Keeps its pin in `.mise/config.toml`, sets `locked = true` there, and adds no root config or lockfile. The guest needs Mise and network access, so do not use this case with `--runner claude`. The manifest lists the hosts. |
| [Default project layout](default-project-layout/case.toml) | Puts shared config, a profile, and file tasks under `.mise/` without the listed root alternatives. Checks a template variable, shared and profile environment values, and a task-only environment value. Checks executable paths for a group entry task, a task under that group, and a flat task outside the group. Checks that each script and `describe` have a print command for the requested values. |
| [Task graph](task-graph/case.toml) | Checks the required `prepare` → `render` → `verify` chain, the ordering-only `report` edge, and the single source declared for `mise watch render`. |
| [Correct task name](correct-task-name/case.toml) | Two user turns. Applies a correction of a task name and keeps the command and the other config. |
| [Migrate root tasks](migrate-root-tasks/case.toml) | Moves root `mise.toml` and `mise.lock` into `.mise/`. Moves mixed one-line and multi-line tasks into `.mise/tasks/` using namespaced folders where appropriate, keeps `.mise/config.toml` free of inline task clutter, and verifies `mise tasks`, `mise run fmt`, and `mise run check` in a guest with no network. |

The checks of the other cases read only the final files. No case starts a watcher. Except for the split root tasks, the checks do not prove that mise discovers the tasks and profile, that a task script runs without an error, that the shared setting is in effect, or that the watcher responds to edits.

The portable cases do not cover local override paths and their lockfiles, use of `mise install --locked` in CI, preservation of task arguments or exit status, or cross-project task discovery.

The cases above name the skill in the prompt. See the [selection cases](selection/README.md) for requests that do not.
