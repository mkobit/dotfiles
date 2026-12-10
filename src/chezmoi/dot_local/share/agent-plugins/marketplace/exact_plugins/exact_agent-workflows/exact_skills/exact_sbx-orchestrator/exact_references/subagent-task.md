# Guest task prompt

Write the prompt with [write-agent-context](../../write-agent-context/SKILL.md). Give the guest the [assignment contract](../../worker-handoff/references/assignment.md), project instructions, and known guest capabilities.
For the private-clone pilot, include the existing tracker and its [sync procedure](tracker.md), eligible scope, explicit publication and tracker authority, and assigned signing-subkey identity.

## Read-only task context

For normal edit and check work, give the guest a verified read-only snapshot or the task in the prompt. The guest does not write to the tracker.
Use [worker handoff](../../worker-handoff/SKILL.md) for work and return.
