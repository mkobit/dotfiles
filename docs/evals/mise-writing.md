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

### Future evaluation

Create a representative fixture and an automated grader when the eval harness supports this skill.
Check the resulting files and task behavior, not only the agent's final response.
Keep the fixture free of private paths, credentials, and session identifiers.
