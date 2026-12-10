# Change return and handoff

## Workspace ownership

Use one writer per workspace. Do not launch nested sandboxes.
For direct mounts, use a dedicated worktree because guest writes appear on the host. For a private clone, keep Git metadata and dependencies in the guest.
For normal edit and check work, choose patch or artifact transport before launch. Include binary files, untracked files, and deletions. The host checks the base and the returned changes before delivery.
For an authorized private-clone pilot, signed pushed commits and the PR are the return path. Use [host delivery](delivery.md).

Return the changes, acceptance evidence, check results, blockers, and any active work. Keep the [run record](recovery.md#durable-host-task-record) available for recovery. A process exit does not prove task completion.
