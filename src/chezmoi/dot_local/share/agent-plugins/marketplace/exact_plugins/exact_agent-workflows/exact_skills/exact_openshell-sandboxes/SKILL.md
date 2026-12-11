---
name: openshell-sandboxes
description: Run or troubleshoot NVIDIA OpenShell sandboxes or refresh guest skills.
---

# OpenShell sandboxes

Run `openshell` and `openshell-doctor` on the host under the central command policy. Run repository tools in the guest.
For agent tasks, the host launches native Codex or AGY in the guest with one prompt/task declaration naming the repository, reviewed base SHA, Bead, required checks, and authorized delivery actions. The guest checks out the repository and performs the authorized task lifecycle, preserving its native session across waits and interruptions.
The host launches sessions, signs reviewed guest commits with the host key, and makes approval decisions. Keep host worktrees, private keys, agent sockets, and raw tokens outside the guest.
Use a separate writable guest clone and default to read-only Git remote access. Use anonymous access for public repositories. For authorized guest delivery, follow the runbook; enable the exact-PR merge route only when that PR's merge is authorized.

- [Runbook](https://github.com/mkobit/dotfiles/blob/main/docs/openshell-bootstrap.md): setup, task dispatch, and host delivery.
- [Host and guest workflow](references/host-and-guest.md): local Gateway, guest commands, and result transfer.
- [Refresh sandbox skills](references/refresh-skills.md): draft tests and guest deployment.
