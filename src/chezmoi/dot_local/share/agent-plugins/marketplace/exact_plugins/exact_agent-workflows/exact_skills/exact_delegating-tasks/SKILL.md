---
name: delegating-tasks
description: Scope and assign probes, research, implementation, or independent review to subagents. Use when dividing work among agents or coordinating their results.
---

# Delegate tasks

Delegate only when the user request and applicable project and harness rules permit it.
Use a supported delegation tool and pass on only the authority the assignment needs.
If delegation is unavailable, work directly when permitted.

## Scope the assignment

Use a read-only probe when the affected files, dependencies, or smallest useful change are unclear.
For research, give the worker a question, source scope, and stop condition.
Use the fastest suitable specialist for a lookup and a stronger specialist when the evidence is incomplete or spans several systems.
Ask for findings with source links or file and line references, including gaps and conflicting evidence.

For implementation, give each worker exclusive ownership of named files, acceptance criteria, and checks.
Sequence overlapping changes.
A shared working tree is not an isolated workspace.
Use the isolation the repository or task requires and verify workspace or context separation before launch.
For sandboxed work, assign the full scoped task and inspect the outputs on the host before committing or publishing.

When independent review is needed, give a separate reviewer the requirements and evidence without the implementer's conclusions.
The root agent owns architecture, branch management, credential-bearing work, final checks, and integration unless the task explicitly assigns that authority elsewhere.

## Use the handoff

Ask implementers for changed paths, checks and results, and blockers.
Verify results before integration.
For unattended work, keep the objective, decisions, active assignments, and next action in the approved session state.
After compaction, check active assignments before starting duplicate work.
