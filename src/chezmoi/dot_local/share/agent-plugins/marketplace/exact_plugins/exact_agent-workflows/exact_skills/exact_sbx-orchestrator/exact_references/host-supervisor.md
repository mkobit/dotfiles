# Host supervisor contract

Use the [assignment contract](../../worker-handoff/references/assignment.md) and [guest prompt](subagent-task.md). Verify the workspace and the return path before launch.
For the private-clone pilot, verify guest Git metadata, eligible queue scope, tracker sync procedure, publishing remote, and dedicated signing identity before launch.
Use the [durable host record](recovery.md#durable-host-task-record) to keep the prompt, host and guest paths, and saved session available after interruption.
The host may stop active observation while the one guest finishes. Use [recovery](recovery.md) before running another writer.

## Shared limits

Record the authorized coordinator model and effort and the available guest models. Keep the coordinator model and session fixed.
For the private-clone pilot, use one implementation writer and a separate reviewer with native capabilities.
Stop on authentication, quota, or unavailable-model errors.
