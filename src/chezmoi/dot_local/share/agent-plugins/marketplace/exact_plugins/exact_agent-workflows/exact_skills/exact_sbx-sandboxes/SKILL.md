---
name: sbx-sandboxes
description: >-
  Inspect or debug Docker Sandboxes and configure repository-owned `.sbx/` environments with the `sbx` CLI.
---

# SBX sandboxes

On the host, use only `sbx` for sandbox operations.
The `docker` CLI cannot manage these sandboxes.
Inside an assigned SBX workspace, run repository commands directly; a missing guest `sbx` binary is expected and does not require nested SBX or host checks.

Use [SBX orchestrator](../sbx-orchestrator/SKILL.md) for delegated coding work and direct `sbx` commands for probes, setup, and command-only requests.
Reuse a matching environment; build, create, or rebuild when the configuration requires it or the environment is missing.
After a restart or lost client, follow [recovery](../sbx-orchestrator/references/recovery.md) before resume or replacement.

The central command policy owns approvals.
Use `sbx help <command path>` for usage, such as `sbx help env exec`, because execution-prefix approval rules also match `sbx env exec --help`.
For denied sockets or login-service errors, follow platform escalation and inspect the retry before diagnosing authentication.
Use `sbx diagnose` with the required platform access.
Check container status with `sbx list` separately from guest binary lookup and command exit codes.

Use [repository bootstrap](../repo-bootstrap/SKILL.md) to prepare a repository for a task.
The repository kit must install and trust the required tools and prepare locked dependencies at creation.
If the guest needs manual setup to run the task, report a setup defect.

Use `workspace.clone: false` for direct-mounted work and `clone: true` for assigned private-clone work.
See the [workspace contract](../sbx-orchestrator/references/nested-execution.md#workspace-ownership) for worktrees and isolated dependencies.
Keep Git delivery, signing, publishing, and tracker changes on the host for normal edit and check work.
An explicit private-clone assignment can grant these actions separately; see [private Git and change return](references/repository-setup.md#private-git-and-change-return).

## Read when needed

- [CLI selection](references/cli-automation.md): select commands, output formats, and environment paths.
- [Authentication](references/authentication.md): misleading login-service errors, access restrictions, expired sessions, and verification codes.
- [Permissions](references/permissions.md): platform access, tool support, and execution scope.
- [Agents](references/agents.md): repository harness selection and AGY setup.
- [Repository setup](references/repository-setup.md): create a repository-owned kit and environment.
- [Environment files](references/environment-files.md): workspace boundaries and dynamic host ports.
- [Upstream pins](references/upstream-pins.md): the reviewed AGY kit revision.
