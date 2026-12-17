---
title: "Dynamic dependencies from declared artifacts"
status: draft
questions: [Q04, Q13, Q19]
decisions: [D08]
---

# Dynamic dependencies from declared artifacts

The user question is: **Which files should the preview show if we cannot know the file list until a step runs?** The first preview names the step and the part of the file list it cannot resolve. After the step produces its result, the preview shows the concrete files to add, change, or remove.

[Buck2 dynamic dependencies](https://buck2.build/docs/rule_authors/dynamic_dependencies/) let a rule use artifact contents that were unavailable during initial analysis. It declares the artifacts it needs to inspect and the output artifacts to bind. Its callback can read the produced artifacts and register the work needed to bind those outputs.

A synthetic plugin adapter packages either Markdown rules or Markdown rules plus an optional configuration fragment. The plugin declares that choice in its manifest inside a pinned archive. The profile declares which adapter and destination it permits. It cannot know which renderer inputs are needed until the manifest is available.

## Paper journey

| What the operator does | What the planner can report |
| --- | --- |
| Inspect the deployment without a cached archive or member manifest. | Show “Plugin file list pending: inspect pinned archive.” Identify the adapter and destination. Mark any dependent exact-directory removals unresolved. |
| Supply the verified archive or its verified member manifest. | Show `rules.md` and, if the manifest selects it, `config.toml`. Compute the file diff and any removals against the resulting list. |
| Try a manifest that refers to an undeclared source or requests an install. | Reject the reference. Reading a manifest does not authorize a source, a destination, or a live action. |
| Change the pinned archive so the optional fragment is no longer selected. | Show the changed package and any newly proposed removal before apply. The old package eval no longer describes these bytes. |

Compare requiring a manifest up front with letting a declared, pure operation produce one. In the latter case, keep the permitted inputs and output boundary visible before discovery. Validate the resolved graph before apply, including cycles, ownership conflicts, and inactive prerequisites. Test both options offline with the same pinned inputs.

A host action that produces information only by changing live state is a different case. If a follow-up depends on its result, the operator should be able to see what is unresolved and review the resolved plan separately. This case does not assume permission to discover new live effects during apply.
