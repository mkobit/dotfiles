---
name: openshell-sandboxes
description: Dispatch repository tasks to NVIDIA OpenShell, troubleshoot sandboxes, or refresh guest skills.
---

# OpenShell sandboxes

For an enrolled repository task, use the host dispatcher from Sol when it is available. Use the current checkout for a task in its repository. For a task in another repository, use the project name from the request.
Give each guest task its own writable clone. Use a separate host dotfiles worktree for each isolated work unit that needs host edits. Keep host worktrees and credentials outside the guest.
Keep normal host approvals and sandbox controls active. Start native Codex Luna with full guest access only after the host verifies the effective OpenShell policy. The host owns approval, signing, and delivery.

- [Dispatch runbook](https://github.com/mkobit/dotfiles/blob/main/docs/openshell-dispatch.md) for project enrollment, dispatch, decisions, and evidence.
- [Bootstrap runbook](https://github.com/mkobit/dotfiles/blob/main/docs/openshell-bootstrap.md) for setup, manual sandbox work, and host delivery.
- [Host and guest workflow](references/host-and-guest.md): local Gateway, guest commands, and result transfer.
- [Refresh sandbox skills](references/refresh-skills.md): draft tests and guest deployment.
