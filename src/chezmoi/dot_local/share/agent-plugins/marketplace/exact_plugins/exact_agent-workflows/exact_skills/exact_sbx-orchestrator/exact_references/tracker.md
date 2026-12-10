# Native tracker coordination

Use the existing tracker and assigned authority from the [assignment contract](../../worker-handoff/references/assignment.md).
For the Beads replica, sync before reads and after writes with `bd sync --no-adopt --remote <remote> --json`.
Use the supplied named remote, never a guessed default. Sync counts as a remote operation and requires authority.

For an authorized atomic claim, use the assigned actor with `bd --actor <run-actor> update <issue> --claim --json`. Sync and read back to confirm scope and owner before implementation.
Recheck scope and owner before publication, merge, or closure. If a claim loses a race or a sync conflicts, use native conflict handling without overriding another owner or introducing a sync service.
After authorized closure, sync and verify the resulting state. If delivery succeeded but closure failed, use [recovery](recovery.md) to finish closure without repeating delivery.
