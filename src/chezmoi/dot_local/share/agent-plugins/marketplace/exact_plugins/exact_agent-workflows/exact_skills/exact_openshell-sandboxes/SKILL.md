---
name: openshell-sandboxes
description: >-
  Use when running or debugging NVIDIA OpenShell sandboxes, working in a guest, or updating the tools and skills available to guests.
---

# OpenShell sandboxes

Follow the [OpenShell runbook](https://github.com/mkobit/dotfiles/blob/main/docs/openshell-bootstrap.md) for setup, task dispatch, and host delivery.
The central command policy controls host command approvals.

- For your first CLI session, read [Host and guest workflow](references/host-and-guest.md).
- To test a draft skill or deploy a reviewed skill change from chezmoi, read [Refresh sandbox skills](references/refresh-skills.md).

Run `openshell` and `openshell-doctor` on the host.
Run repository tools directly inside the guest.
Use a separate guest clone in a writable directory.
Give the guest read-only access to Git remotes.
Use anonymous Git access for public repositories.
Keep host worktrees, private keys, agent sockets, and raw tokens outside the guest.

Return the guest result for host review.
The host controls signing, pushes, and pull requests.
