---
name: bead-autopilot
description: >-
  Run a batch of ready Beads issues when the user requests autonomous execution, optionally scoped to an epic.
allowed-tools:
  - Bash(bd prime:*)
  - Bash(bd gate:*)
  - Bash(bd ready:*)
  - Bash(bd show:*)
  - Bash(bd update:*)
  - Bash(bd unclaim:*)
  - Bash(bd worktree:*)
  - Bash(bd create:*)
  - Bash(bd dep:*)
  - Bash(bd close:*)
  - Bash(bd kv:*)
  - Bash(bd merge-slot:*)
  - Bash(git worktree:*)
  - Bash(git status:*)
  - Bash(git add:*)
  - Bash(git commit:*)
  - Agent
---

# Autonomous Beads loop

Use a limit of three issues unless the user specifies a limit.
Save the epic, limit, and each attempted issue ID under a unique `bd kv` run key before starting the issue.
On resume, reconcile those IDs with current issue state before selecting more work.
Count distinct attempts, including failures and blocked issues, against the limit.
Return the run key if the user can resume the run. Clear it when the run ends.

Use the ready filter and claim rules in `bead-delegate`. Add `--parent <epic-id>` for epic scope.
Inspect individual gates with `bd gate list <id> --json`; `bd gate check` can close gates across the database.
Resolve an external gate only when the run authorizes it and its condition is verified.

Use `bead-delegate` for each issue. Do not retry an attempted issue unless resuming work the run still owns.
Run issues in parallel only when their target files do not overlap.
Acquire `bd merge-slot` for each authorized rebase or merge and release the slot afterward.

Stop when the limit is reached, no unattempted work is eligible, or the same critical repository or CI check fails across multiple issues.
Use `bead-hitl` when the remaining work needs human decisions.
