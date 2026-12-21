---
name: openshell-sandboxes
description: Run or troubleshoot NVIDIA OpenShell sandboxes or refresh guest skills.
---

# OpenShell sandboxes

Run `openshell` and `openshell-doctor` on the host under the central command policy. Run repository tools in the guest.
Launch sandboxes with native `openshell sandbox create` (or a Gateway template created via `openshell sandbox template create` to share image, sizing, and non-secret `--env` defaults) rather than wrapper scripts. Non-interactive Codex runs isolate writable state in `CODEX_HOME=/sandbox/.codex-dispatch` and run with `-a never --ignore-user-config` against `codex-dispatch.json` (which permits the Codex WebSocket endpoint).
For agent tasks, the host launches native Codex or AGY in the guest with one prompt/task declaration naming the repository, reviewed base SHA, Bead, required checks, and authorized delivery actions.
The host launches sessions and sets isolation and egress boundaries. Sign commits inside the guest with a dedicated signing-only key; keep host worktrees, primary private keys, agent sockets, and raw host tokens outside the guest.
Use a separate writable guest clone and default to read-only Git remote access. Use anonymous access for public repositories. For authorized guest delivery, follow the runbook; enable the exact-PR merge route only when that PR's merge is authorized.

- [Locked sandbox requirements](https://github.com/mkobit/dotfiles/blob/main/docs/designs/openshell-setup.md#locked-sandbox-requirements-openshell--sbx): isolation, egress, autonomy, guest signing, fast tool/plugin ingestion, and NFRs.
- [Runbook](https://github.com/mkobit/dotfiles/blob/main/docs/openshell-bootstrap.md): setup, task dispatch, templates, and host delivery.
- [Host and guest workflow](references/host-and-guest.md): local Gateway, templates, guest shells, and guest isolation.
- [Refresh sandbox skills](references/refresh-skills.md): draft tests and guest deployment.
