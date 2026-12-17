---
title: Remaining paper port coverage
status: draft
questions: [Q09, Q11, Q12, Q13, Q14, Q15, Q16, Q17, Q18]
---

# Remaining paper port coverage

The current examples cover rule syntax, profile inputs, externals, shared-file edits, and package selection.
The remaining cases should test what happens when a host already has state, an input changes, or an operation fails.
These cases can also show which features belong in the replacement and which should stay with a separate tool.

| Priority | Paper case | What the case must explain |
| --- | --- | --- |
| 1 | Render one package across environments | Give Gemini Web, a sandbox, and a dev machine the same input. Compare plans, package bytes, and unsupported operations. See the draft [cross-environment case](../environments.md#paper-case-one-package-across-three-environments). |
| 2 | Interrupt an apply to a plugin directory | A base and overlay contribute to one exact directory. Keep an unmanaged local subtree. Interrupt after the files change and before registration. Identify the owner and recovery step at each point. The [base ownership notes](https://github.com/mkobit/dotfiles/blob/83e12a8372a86fc557c67e0141b1547365e7407f/docs/proposals/chezmoi-convergence/topics/file-ownership-and-recovery.md) give context. |
| 3 | Change inputs after evaluation | Render and evaluate a templated skill. Change an unrelated file, the skill template, an overlay choice, a resolved pin, or the live file an edit reads. Show which changes invalidate the package result, the plan, or the installer trigger. See [Python dependencies](https://github.com/mkobit/dotfiles/blob/83e12a8372a86fc557c67e0141b1547365e7407f/docs/proposals/chezmoi-convergence/topics/python-dependencies.md). |
| 4 | Bootstrap a host with limited access | Plan on a fresh host that lacks one provider. Repeat with a restricted profile and an offline cache. Distinguish a missing tool, an unavailable artifact, and an action that requires permission. Keep fetching, updating pins, and deploying separate. See [host choices and execution timing](https://github.com/mkobit/dotfiles/blob/83e12a8372a86fc557c67e0141b1547365e7407f/docs/proposals/chezmoi-convergence/topics/host-choices-and-execution-timing.md). |
| 5 | Explain a slow or failed apply | Show a lock wait, an archive fetch, a filter, and a failing child process. Report the active step, what delayed completion, and the results without a terminal or full debug logs. See [run diagnostics](run-diagnostics.md). |
| 6 | Check file and secret boundaries | Include a private config, a link to a pinned binary, and a create-once file with a local edit. Show mode changes, link targets, and safe output. Decide what to do when the same file must change type or a secret value cannot appear in a preview. |

Track the decision separately from the example and what the operator sees:

| Feature | Decision | Paper example | User journey |
| --- | --- | --- | --- |
| Portable render and host execution | Accepted direction: [D06](../decisions/d06.md) and [D07](../decisions/d07.md); integration open in [Q18](../questions/q18.md) | Draft: [one package across three environments](../environments.md#paper-case-one-package-across-three-environments) | Draft: [portable outputs and host results](../environments.md#compare-the-results) |
| File type, permissions, and creation | Open: [Q15](../questions/q15.md) | Draft: [file rules](file-attributes.md#trial-declarations) | Draft: [preview, local edit, and type change](file-attributes.md#paper-journey) |
| Deployment ordering | Accepted: [D08](../decisions/d08.md) | Draft: [action graph](action-graph.md#trial-declarations) | Draft: [selection, failure, and retry](action-graph.md#paper-journey) |
| Shared-file edit contract | Accepted: [D09](../decisions/d09.md); selectors open in [Q20](../questions/q20.md) | Draft: [text and structured edits](shared-file-edits.md) | Draft: [local text change](shared-file-edits.md#plain-text-edit) and [array reorder](shared-file-edits.md#selection-change-and-ownership) |
| Dynamic dependencies | Open: [Q19](../questions/q19.md) | Draft: [plugin manifest](dynamic-dependencies.md) | Draft: [inspect, resolve, and review](dynamic-dependencies.md#paper-journey) |
| Workload tool provisioning | Open: [Q21](../questions/q21.md) | Draft: [catalog tool variants](catalog-tool-variants.md) | Draft: [stage, run, or install](catalog-tool-variants.md#paper-journey) |
| Run timing and diagnostics | Open: [Q12](../questions/q12.md) | Draft: [event and timing contract](run-diagnostics.md#trial-contract) | Draft: [slow, warm, and interrupted runs](run-diagnostics.md#paper-journey) |
| Manual actions | Open: [Q22](../questions/q22.md) | Draft: [manual browser import](manual-actions.md#trial-declaration) | Draft: [request, skip, confirm, and verify](manual-actions.md#paper-journey) |
| Action rerun and recovery | Open: [Q06](../questions/q06.md) | Draft: [rerun and service restore cases](action-graph.md#paper-journey) | Missing: complete an interrupted action and show the next plan |

Use target lookup as a check in every case. Start with the target path and find its source.
Start with the source and find every selected target. If the rule did not select an output, explain why.
This makes [source lookup](https://github.com/mkobit/dotfiles/blob/83e12a8372a86fc557c67e0141b1547365e7407f/docs/chezmoi-friction.md#finding-files-in-the-source-tree) an interface requirement, even when the path names are ordinary.

Before calling the paper port complete, map each current source family to a case.
Mark its behavior as preserve, change, retire, or out of scope with an owner.
Do not infer that an example covers every script in its family.
Record semantics that need a new rule separately from semantics that fit in the planner, executor, or one provider.
