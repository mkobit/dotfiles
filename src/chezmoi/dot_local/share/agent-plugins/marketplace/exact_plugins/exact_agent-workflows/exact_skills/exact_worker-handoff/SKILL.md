---
name: worker-handoff
description: Accept a bounded worker assignment, select one eligible item when authorized to work a queue, and return evidence that lets the coordinator resume.
---

# Worker handoff

Confirm the [assignment](references/assignment.md) and reconcile the project's latest state before acting.
Use [repository bootstrap](../repo-bootstrap/SKILL.md) to check guest readiness.

For an authorized queue task, select one eligible unit in one active guest.
Use the project's native tracker procedure, including the [Beads replica guidance](../sbx-orchestrator/references/tracker.md) when applicable.
A prompt or issue can define the work without a tracker.

The host owns delivery and tracker changes for normal edit and check tasks.
Perform only the tracker, signing, and delivery operations that the assignment explicitly grants.
Tool or credential access does not grant authority.

Use [architect scoping](../architect-scoping/SKILL.md) to assess the unit.
Use native subagents for any permitted delegation; do not start nested sandboxes.
For explicitly assigned guest delivery, follow the [delivery procedure](references/delivery.md), which requires a separate reviewer.
Otherwise, record progress and next steps in the project's existing records, and return the requested evidence.
