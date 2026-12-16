# Mise writing evals

These portable cases apply the `mise-writing` skill to synthetic projects. See [Run a skill eval](run-skill-eval.md) to stage and run them.

| Case | What the grader checks |
| --- | --- |
| [Split root tasks](../../evals/mise-writing/split-root-tasks/case.toml) | Moves two task groups to `.mise/conf.d/`. Keeps their names and commands and the requested shared setting in the root config. |
| [Add missing lockfile](../../evals/mise-writing/add-missing-lockfile/case.toml) | Produces a lockfile for an existing tool without changing its pin. |
| [Default project layout](../../evals/mise-writing/default-project-layout/case.toml) | Puts shared config, a profile, and file tasks under `.mise/` without the listed root alternatives. Checks a template variable, shared and profile environment values, and a task-only environment value. Checks executable paths for a group entry task, a task under that group, and a flat task outside the group. |
| [Task graph](../../evals/mise-writing/task-graph/case.toml) | Checks the required `prepare` → `render` → `verify` chain, the ordering-only `report` edge, and the single source declared for `mise watch render`. |

The portable grader reads the final files. It does not run tasks or start a watcher. It does not prove that mise discovers the tasks and profile, that the task scripts produce the requested output, or that the watcher responds to edits. The original runtime pilot runs the two tasks in the split case.

The portable cases do not cover local override and lockfile paths, the locked install policy, preservation of task arguments or exit status, or cross-project task discovery.
