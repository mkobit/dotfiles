---
title: "Action dependencies in a deployment"
status: draft
questions: [Q06, Q10, Q11, Q13]
decisions: [D08]
---

# Action dependencies in a deployment

A synthetic editor needs an installed helper, a settings edit, and a registration action. The profile also deploys an unrelated shell config. The operator wants to see which operations can proceed when the helper is unavailable.

The [action graph decision](../decisions/d08.md) borrows declared edges and separate analysis from [Bazel](https://bazel.build/extending/rules) and [Buck2](https://buck2.build/docs/rule_authors/writing_rules/). A rendered artifact and a live effect are different prerequisites. Reading generated package bytes does not imply the package was deployed. An action that needs the installed files must declare that dependency. The [base example](README.md#base-declarations) declares both because its registration reads the package and needs it at the destination.

## Trial declarations

```starlark
place(
    name="editor-helper",
    source=external("editor", member="helper"),
    dest=".local/bin/example-editor-helper",
    mode="0755",
)

edit(
    name="editor-settings",
    dest=".config/example-editor/config.toml",
    change=fields("toml", set={("plugins", "enabled"): True}),
    requires=["editor-helper"],
)

action(
    name="register-editor",
    provider="example-editor.register",
    requires=["editor-settings"],
    inputs={"package": output("editor-plugin")},
)
```

Here, `output("editor-plugin")` refers to a rendered package supplied separately. It does not add a prerequisite that the plugin be present at a live path. `requires` is a trial name for a live prerequisite. The helper must be present before apply writes the settings. It supplies no bytes to the settings edit. The planner can compute the [candidate settings](shared-file-edits.md#inputs-and-outputs) from a snapshot even if the helper is not installed.

## Paper journey

| What the operator does | What the plan or apply reports |
| --- | --- |
| Stage the editor package for an eval. | Render the package without installing the helper, editing live settings, or registering the plugin. |
| Select the whole deployment on a fresh machine. | Schedule helper placement → settings edit → registration. The shell config has no ordering edge to that chain. |
| Select registration in an overlay that leaves the helper inactive. | Name the dependency path to the inactive helper. Do not silently select the install. A profile that uses an existing helper must declare it and the planner must check it. |
| Repeat with the helper already in the desired state. | The helper prerequisite is satisfied without a write. The registration policy determines whether to run again. |
| Apply with a helper placement that fails. | Dependent nodes are blocked. Whether independent nodes continue is an execution policy the plan must state. |
| Add a dependency from helper placement back to registration. | Reject the cycle during planning and show the path through all three nodes. |

Compare these separate rerun policies using the same graph: a check of current host state, a one-time action with a stable identity, an action keyed by declared input digests, and a manually requested task. Decide the scope of the success record and what is safe to retry after failure. A change in an unrelated config must not count as an input change unless the action declares it.

A second case stops a running service, replaces a file, and restores the service. A dependency that requires a successful write would block the restore after a failure. Decide whether to support an explicit completion edge or put stop, write, and restore behind one provider contract. An ordinary success dependency does not solve that case.

A third case moves a registration to a new address. A provider cannot always express this as remove and then add.
Removing a Claude Code marketplace also deletes the options, secrets, and data of its plugins, so the [installer](../../../../../src/python/ai_content/README.md#install) reports the refused move and leaves the removal to a person.
For Codex, the [host rules](../../../../designs/ai-content-lifecycle.md#host-rules) do use remove and then add.
A provider contract needs separate operations for move, disable, and remove, and must say what each one deletes.

See [dynamic dependencies](dynamic-dependencies.md) for cases where artifact contents are needed to finish the plan.
See [run diagnostics](run-diagnostics.md#paper-journey) for a timed run where independent work overlaps a fetch.
