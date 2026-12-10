---
name: openshell-sandboxes
description: >-
  Run or troubleshoot NVIDIA OpenShell sandboxes, work in a guest, or refresh guest tools and skills.
---

# OpenShell sandboxes

- For setup, task dispatch, or host delivery, use the [OpenShell runbook](https://github.com/mkobit/dotfiles/blob/main/docs/openshell-bootstrap.md).
- For guest lifecycle commands and result transfer, use [Host and guest workflow](references/host-and-guest.md).
- To test a draft skill or deploy a reviewed skill change from chezmoi, read [Refresh sandbox skills](references/refresh-skills.md).

Run `openshell` and `openshell-doctor` on the host under the central command policy.
Run repository tools directly inside the guest.
Use a separate guest clone in a writable directory.
Give the guest read-only access to Git remotes.
Use anonymous Git access for public repositories.
Keep host worktrees, private keys, agent sockets, and raw tokens outside the guest.

Return the guest result for host review before the host signs, pushes, or opens a pull request.
