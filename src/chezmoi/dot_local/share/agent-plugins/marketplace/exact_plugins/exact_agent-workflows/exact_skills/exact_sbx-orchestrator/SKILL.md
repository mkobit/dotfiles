---
name: sbx-orchestrator
description: Coordinate authorized coding work in SBX, from guest launch to recovery and handoff.
---

# SBX orchestrator

Use direct SBX commands for probes or command-only requests.
Use a host supervisor to launch a separate guest coding harness for delegated edits.
The root coordinator can supervise directly if no native host subagent is available.
Host tools stay on the host; the guest edits, checks, and repairs its assigned files in the guest workspace.

For normal edit and check tasks, the host reviews the returned changes and retains branch, tracker, signing, and delivery authority.
Give the guest [read-only task context](references/subagent-task.md#read-only-task-context).
An explicit [private-clone pilot assignment](references/delivery.md) can give the guest tracker and delivery authority for one unit without a routine host review pause.

Task authorization covers the assigned loop and the host worktree and environment setup it needs.
It does not authorize host policy changes or broader scope.
Ask when authority, platform permission, or a required credential action is missing.

## Coordinate a task

1. Select a branch and worktree using the [workspace contract](references/nested-execution.md#workspace-ownership).
2. Save the task, baseline, and task pointer in a [durable host record](references/recovery.md).
3. Give the supervisor the [host contract](references/host-supervisor.md) and a separate [guest prompt](references/subagent-task.md). Use [write-agent-context](../write-agent-context/SKILL.md) when drafting the prompt.
4. Verify [environment readiness](../sbx-sandboxes/references/repository-setup.md#environment-readiness), set [shared limits](references/host-supervisor.md#shared-limits), and [launch the worker](references/worker-launch.md).
5. Update the host record as work progresses. Use the [recovery procedure](references/recovery.md) after an interruption.
6. Return the result to the calling thread using the [handoff contract](references/nested-execution.md).

Use [sbx-sandboxes](../sbx-sandboxes/SKILL.md) for SBX lifecycle, configuration, authentication, permissions, and CLI commands.
