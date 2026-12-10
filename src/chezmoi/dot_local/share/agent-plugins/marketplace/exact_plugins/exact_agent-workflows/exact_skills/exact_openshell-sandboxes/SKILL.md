---
name: openshell-sandboxes
description: Run or troubleshoot NVIDIA OpenShell sandboxes or refresh guest skills.
---

# OpenShell sandboxes

Run `openshell` and `openshell-doctor` on the host under the central command policy. Run repository tools in the guest.
Use a separate writable guest clone and default to read-only Git remote access. Use anonymous access for public repositories.
Keep host worktrees, private keys, agent sockets, and raw tokens outside the guest. Return results for host review and delivery unless the task explicitly authorizes the runbook's GitHub App guest delivery.

- [Runbook](https://github.com/mkobit/dotfiles/blob/main/docs/openshell-bootstrap.md): setup, task dispatch, and host delivery.
- [Host and guest workflow](references/host-and-guest.md): local Gateway, guest commands, and result transfer.
- [Refresh sandbox skills](references/refresh-skills.md): draft tests and guest deployment.
