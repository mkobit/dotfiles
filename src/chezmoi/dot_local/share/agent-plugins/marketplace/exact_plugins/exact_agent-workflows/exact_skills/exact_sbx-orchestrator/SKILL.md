---
name: sbx-orchestrator
description: Launch, recover, or receive results from delegated coding work in Docker Sandboxes.
---

# SBX orchestrator

For a probe or command-only request, use [direct SBX commands](../sbx-sandboxes/SKILL.md).
For delegated edits, a host supervisor starts a separate guest coding process. The root can supervise directly without a native host subagent.

Before launch, use the [workspace contract](references/nested-execution.md#workspace-ownership), [host contract](references/host-supervisor.md), and [readiness checks](../sbx-sandboxes/references/repository-setup.md#environment-readiness).
Supply the separate [guest prompt](references/subagent-task.md) and save the [durable host record](references/recovery.md#durable-host-task-record).
Use [worker launch](references/worker-launch.md) and follow [recovery](references/recovery.md) after an interruption.

Use the [assignment contract](../worker-handoff/references/assignment.md) to determine who can sign, publish, or change the tracker. For an authorized private-clone pilot, read [host delivery](references/delivery.md).
