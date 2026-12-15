---
name: openshell-sandboxes
description: Run or troubleshoot NVIDIA OpenShell sandboxes or refresh guest skills.
---

# OpenShell sandboxes

Run `openshell`, `openshell-doctor`, and `openshell-run` on the host under the central command policy (interactive/dispatch launches require approval). Run repository tools in the guest.
For any repository at a reviewed commit, prefer `openshell-run` as the host kickoff across autonomous (`--mode codex`, default), human (`--mode interactive`), and HITL (`--provider`, `--sign-session`) workflows. Non-interactive Codex runs isolate writable state in `CODEX_HOME=/sandbox/.codex-dispatch` and run with `-a never --ignore-user-config` against `codex-dispatch.json` (which permits the Codex WebSocket endpoint).
For agent tasks, the host launches native Codex or AGY in the guest with one prompt/task declaration naming the repository, reviewed base SHA, Bead, required checks, and authorized delivery actions.
The host launches sessions, signs reviewed guest commits with `sign-commit.py` (single-commit verified mode or `--session` for multi-commit sessions), and makes approval decisions. Keep host worktrees, private keys, agent sockets, and raw tokens outside the guest.
Use a separate writable guest clone and default to read-only Git remote access. Use anonymous access for public repositories. For authorized guest delivery, follow the runbook; enable the exact-PR merge route only when that PR's merge is authorized.

- [Runbook](https://github.com/mkobit/dotfiles/blob/main/docs/openshell-bootstrap.md): setup, `openshell-run` flags, and host delivery.
- [Host and guest workflow](references/host-and-guest.md): `openshell-run` workflows, image tags, guest shells, and result transfer.
- [Refresh sandbox skills](references/refresh-skills.md): draft tests and guest deployment.
