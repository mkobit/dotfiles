---
name: architect-scoping
description: >-
  Scope an assigned Docker Sandbox (SBX) work unit and check whether the guest can complete it.
---

# Architect scoping

Use the [assignment](../worker-handoff/references/assignment.md) to select the smallest unit that can meet its acceptance criteria.
Record any deferred work in the project's existing records.

Keep the coordinator model fixed for the run.
Use only native subagent models and reasoning settings that both the assignment and harness permit.
Do not start nested sandboxes or disable required checks.
If the guest lacks a required capability, report the missing capability and the evidence.
