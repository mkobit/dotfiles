---
name: sbx-sandboxes
description: Start, inspect, troubleshoot, or configure Docker Sandboxes (SBX) for interactive or delegated work.
---

# SBX sandboxes

Run `sbx` on the host under the central command policy. The `docker` CLI cannot manage SBX sandboxes.
Inside a guest, run repository commands directly; the guest has no `sbx`.
Keep `~/.config/github-apps/*.pem`, human signing keys, and raw host tokens outside every guest.

From a GitHub repository without its own environment, run `sbx-here` for a private-clone sandbox with a read-only token for that repository.
Add `--author` only when the user asks for write access. `sbx-here rm` removes the sandbox and its token.
The user approves the plan; never add `--force` for them.
`sbx-here` ignores repository environment files and refuses git worktrees.

To start an interactive sandbox from a tracked environment, run `sbx env run .sbx/sbxenv.yaml --env-arg agent=<agent>` (or `sbx env run` with no path to merge `~/.sbxenv.yaml` defaults with `./sbxenv.yaml`).
For an ad-hoc sandbox with a repository kit, run `sbx create <agent> --kit ./.sbx/kit` (or `sbx run <agent>`).

- Read [CLI and authentication](references/cli-and-auth.md) for command selection, JSON output, permissions, teardown and pruning, and sign-in or socket failures.
- Read [environments and kits](references/environments-and-kits.md) before editing `.sbx/sbxenv.yaml`, composing v3 mixins, or checking guest readiness.
- Read [delegated runs](references/delegated-runs.md) before launching a non-interactive worker, recovering an interrupted run, or binding GitHub App tokens.
- See [sandbox isolation design](https://github.com/mkobit/dotfiles/blob/main/docs/designs/sandbox-isolation.md) for shared isolation, egress, and signing boundaries.
