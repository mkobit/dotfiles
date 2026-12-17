---
title: Execution environments
status: draft
questions: [Q18]
---

# Execution environments

Design the Rust library so a caller can resolve rules and render a package without access to a live home directory.
The portable part takes explicit source files, facts, input values, pins, and any snapshots that edits need.
It returns a plan and generated files or explains which inputs are missing.
Keep host operations behind interfaces. A caller provides only the operations its environment permits.

| Environment | First case to design | What remains open |
| --- | --- | --- |
| Gemini Web | Supply source and input files and retrieve the rendered package or plan. | Confirm what can execute and which artifacts can enter or leave that workflow. Consider an integration that invokes the Rust library elsewhere if the web host cannot run it. |
| Sandbox | Render and apply to a disposable root. Run only the selected actions that the sandbox supports. | Decide how to supply host facts, cached artifacts, and credentials. Show what is unavailable. |
| Real development machine | Inspect a plan, apply selected changes, and retry a failed action. | Define filesystem access, ownership records, process execution, permissions, and recovery. |

Use the same rules and inputs to generate a templated skill in each environment.
When the inputs and supported file features match, the rendered package must match.
Apply is a separate operation. The same plan can contain an action a host cannot perform.
Report that action as unsupported with its reason. Do not report a full apply as successful.
If a plan requires an unobserved live file, request a snapshot or report the edit as unresolved.

Do not choose Wasm, a hosted service, or a native wrapper for Gemini Web before checking its capabilities.
Do not make the native CLI the only interface to the library.
