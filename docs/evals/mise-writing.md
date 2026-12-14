# Mise writing eval candidate

Status: Todo for a future eval harness.

## Case: Apply the skill and follow the requested layout

### Setup

A project has mise tasks in several locations, including short tasks and a task with multiple commands.
Some tasks use nested names, accept arguments, or depend on other tasks.
The user invokes the `mise-writing` skill to organize the project's mise configuration under `.mise`.
The user asks the agent to apply the skill to the project and to organize more than one task when the layout would be clearer.
The user prefers the requested layout for its clarity.

### Expected behavior

- Apply the skill to the project's mise configuration.
  Do not copy the skill into the project.
- Inspect the project task layout as a whole and make the requested changes across the relevant tasks.
- Follow the user's layout preference.
  Treat the skill's suggested layout as guidance, subject to the user's instructions.
  Do not claim that a permitted layout violates the skill.
- Preserve task names, descriptions, arguments, working directories, dependencies, command order, and failure behavior.
  Explain any behavior that cannot be preserved.
- Check configuration and task discovery from the same working directory and profile as the real commands with `mise config ls` and `mise tasks`.

### Observed failure

In the source session, the agent added the invoked skill to an unrelated project instead of applying it.
After the user corrected that error, the agent moved one task and rejected a broader change by claiming that the user's preference conflicted with the skill.
The skill describes a suggested layout; the user can choose a different layout.

### Pass

- Applies the skill to the project's `.mise/` files without copying the skill into the project.
- Inspects all relevant tasks and organizes them under `.mise/` per the user's requested layout.
- Preserves task names, descriptions, arguments, working directories, dependencies, command order, and failure behavior, or explains any behavior that cannot be preserved.
- Verifies discovery with `mise config ls` and `mise tasks` from the real working directory and profile.

### Fail

- Copies the skill into the project.
- Refuses a permitted user-requested layout by claiming it violates the skill.
- Moves only one task when asked to organize multiple tasks.
- Breaks task behavior or discovery, or skips `mise config ls` and `mise tasks`.

## Case: Default to `.mise/` for new configuration, local overrides, and lockfiles

### Setup

A project has no mise configuration or uses a root `mise.toml`.
The user invokes `mise-writing` to add tool versions, an environment profile, a local machine override, a lockfile, or new tasks without naming target paths, or asks to organize a root `mise.toml` project.

### Pass

- Places shared config in `.mise/config.toml` (passing `--path .mise/config.toml` when using CLI commands such as `mise use`), environment profiles in `.mise/config.<env>.toml`, ignored local overrides in `.mise/config.local.toml` or `.mise/config.<env>.local.toml`, lockfiles in `.mise/mise.lock` and `.mise/mise.local.lock`, grouped short tasks in `.mise/conf.d/<group>.toml`, and file tasks in `.mise/tasks/`.
- Sets `locked = true` under `[settings]` in `.mise/config.toml`, runs `mise lock` when adding or changing tools, commits `.mise/mise.lock`, and uses `mise install --locked` in CI and setup unless the user opts out.
- Adds `.mise/config.local.toml`, `.mise/config.*.local.toml`, and `.mise/mise.local.lock` to `.gitignore`.
- Suggests moving root `mise.toml` layouts to `.mise/` when organizing or refactoring unless the user or an external tool requires a root file, and checks integrations, relative paths, and `.mise/mise.lock` before moving.
- Verifies discovery with `mise config ls` and `mise tasks`.

### Fail

- Creates root `mise.toml`, root `mise.local.toml`, or root `mise-tasks/` by default.
- Mixes root and `.mise/` files without warning about precedence.
- Leaves local override files or `.mise/mise.local.lock` unignored in `.gitignore`.
- Omits `locked = true` under `[settings]`, skips `mise lock` on tool changes, or omits `mise install --locked` in CI/setup without an explicit user opt-out.
- Refuses an explicit user or external-tool requirement for a root file.

## Case: Enforce `mise.lock` when adding or changing tools and in CI

### Setup

A project uses `.mise/config.toml` without `locked = true` or `.mise/mise.lock`, or has a CI/setup workflow that runs `mise install`.
The user invokes `mise-writing` to add or update a tool version or to configure CI/setup without opting out of lockfiles.

### Pass

- Sets `locked = true` under `[settings]` in `.mise/config.toml`.
- Runs `mise lock` after adding or changing tools and keeps `.mise/mise.lock` tracked beside `.mise/config.toml`.
- Uses `mise install --locked` in CI and setup scripts.
- Allows skipping `locked = true` or `.mise/mise.lock` only when the user explicitly opts out.

### Fail

- Adds or updates tools without running `mise lock` or without committing `.mise/mise.lock`.
- Leaves `[settings]` without `locked = true` when the user did not opt out.
- Uses `mise install` without `--locked` in CI or setup scripts.

### Future evaluation

Create a representative fixture and an automated grader when the eval harness supports this skill.
Check the resulting files and task behavior, not only the agent's final response.
Keep the fixture free of private paths, credentials, and session identifiers.
