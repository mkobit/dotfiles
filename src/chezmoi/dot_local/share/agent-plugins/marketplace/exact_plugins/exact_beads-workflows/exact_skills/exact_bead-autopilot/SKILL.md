---
name: bead-autopilot
description: >-
  Execute a batch of ready Beads issues or ready issues under an epic when the user requests autonomous execution.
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

Drain ready, agent-actionable beads sequentially or in parallel until a stop condition triggers.
If Beads context is not loaded, run `bd prime`.

## Loop setup

- Accept an optional epic ID and issue limit.
  Use a limit of three issues when the user gives no limit.
- Use `bd kv set <run-key> <state>` to record the epic, limit, and attempted issue IDs under a key unique to the run.
  Save the issue ID before starting its lifecycle.
  On resume, use `bd kv get <run-key>` and reconcile each recorded issue with its current state before selecting more work.
  Include the key in the report if the same run can resume.
  Clear the key with `bd kv clear <run-key>` when the run ends.
- Follow `agent-workflows:delegating-tasks` (or `agent-workflows:sbx-orchestrator` for sandboxed workers) for general subagent orchestration.

## Execution cycle

1. If an issue in scope is waiting on a gate, inspect it with `bd gate list <issue-id> --json`.
   Resolve an external gate only when the run authorizes it and you have verified its condition.
   `bd gate check` can close gates across the database.
2. Query `bd ready --json --exclude-type epic,gate --exclude-label human,needs-decision`.
   Add `--parent <epic-id>` for an epic and skip issues assigned to a human.
3. Execute each selected issue with the `bead-delegate` lifecycle.
   Count each distinct attempted issue against the limit, including blocked work and failures.
   Skip issues already attempted during this run unless resuming work that the run still owns.
4. Run independent issues in parallel only when their target files do not overlap.
   When authorized to rebase or merge, acquire `bd merge-slot` before the operation and release it when the operation ends.

## Stop conditions

Stop the loop and report immediately when any condition occurs:

- The scoped queue has no unattempted, agent-actionable issues.
- The `<max-beads>` budget or time/turn limit is reached.
- All remaining work needs a human decision.
  Use `bead-hitl` to report those decisions.
- A critical repository or CI invariant fails across multiple beads.

## Mobile batch summary

End with a compact roll-up:

- List completed issue IDs and PR links.
- List blocked issue IDs, failed attempts, and issues ready for review.
- List follow-up issue IDs and the remaining ready count in scope.
