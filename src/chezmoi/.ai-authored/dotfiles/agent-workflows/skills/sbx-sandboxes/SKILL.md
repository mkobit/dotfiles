---
name: sbx-sandboxes
description: Start, inspect, troubleshoot, or configure Docker Sandboxes (SBX) for interactive or delegated work.
---

# SBX sandboxes

Run `sbx` on the host under the central command policy. The `docker` CLI cannot manage SBX sandboxes.
Inside a guest, run repository commands directly; the guest has no `sbx`.
Keep `~/.config/github-apps/*.pem`, human signing keys, and raw host tokens outside every guest.

A guest can read every file in the directory that you mount, including untracked files, so mount an empty directory and clone in the guest.

- Read [start a sandbox](references/starter.md) when the user asks to start a sandbox or workers, or wants a command to start one.
- Read [CLI and authentication](references/cli-and-auth.md) for command selection, JSON output, permissions, teardown and pruning, and sign-in or socket failures.
- Read [environments and kits](references/environments-and-kits.md) before editing `.sbx/sbxenv.yaml`, composing v3 mixins, or checking guest readiness.
- Read [delegated runs](references/delegated-runs.md) before launching a non-interactive worker, recovering an interrupted run, or binding GitHub App tokens.
- See [sandbox isolation design](https://github.com/mkobit/dotfiles/blob/main/docs/designs/sandbox-isolation.md) for shared isolation, egress, and signing boundaries.
