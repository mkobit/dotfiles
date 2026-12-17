---
title: "Keep manual actions available after apply"
status: draft
questions: [Q06, Q12, Q14, Q22]
decisions: [D08]
---

# Keep manual actions available after apply

A browser can require the operator to import preferences through its own UI. DotSync can prepare an import file, but having a terminal does not mean the operator asked to open the browser or is ready to complete the import. A sandbox can render the same file without access to the browser.

Chezmoi's [script conditions](https://www.chezmoi.io/user-guide/use-scripts-to-perform-actions/) track successful script runs. A script that exits successfully when no terminal is present can consume a change trigger without doing its work. A script can also return success after the user skips a prompt. DotSync needs to represent both cases without recording a completed import.

## Trial declaration

```starlark
action(
    name="import-browser-preferences",
    provider="manual.import",
    inputs={"preferences": output("browser-preferences")},
    activation="explicit",
)
```

The field and provider names are provisional. Use the existing `action` rule and [dependency graph](action-graph.md). The declared input identifies the rendered file and its digest. It does not imply live placement or authorize browser changes. Try an explicit run command such as `dotsync run //browser:import-browser-preferences`. A plan may list the action and its prerequisites, but selecting the profile or having a terminal does not select it for execution.

Compare a separate run command with an explicit apply option that names the manual action. Both must keep ordinary apply free of prompts from manual actions. A terminal prompt is one possible interaction surface. An embedded host may offer its own UI. A run that needs interaction and has no suitable UI reports the missing capability and leaves the action pending.

## Paper journey

| What the operator does | What DotSync reports |
| --- | --- |
| Apply a profile with or without a terminal. | Perform selected automatic work. Report the browser import as pending and show how to request it. Do not open the browser. |
| Render in a sandbox for evaluation. | Produce the import file without requiring browser access or evidence of an import. |
| Request the import from a host that cannot present the instructions or collect a response. | Report that interaction is unavailable. Leave the import pending for the same input digest. |
| Open the import instructions, then skip or cancel. | Record where the attempt stopped, if it started. Keep the import pending. A staged file or an open browser is not completion. |
| Confirm the import. | Record the confirmation against this input and destination. If a provider independently checks the result, report it as verified. |
| Change a preference or switch browser profiles. | Show a new pending import for the changed input or destination. Do not reuse confirmation from the previous one. |
| Select an automatic action that requires this import. | Report the prerequisite as blocked until it meets the required evidence. Do not start the manual action implicitly. |

The [timing report](run-diagnostics.md) should distinguish machine work from time waiting for the operator. When the host cannot observe work in the browser, show that the import is awaiting confirmation. Do not label the full interval as work done by DotSync.
