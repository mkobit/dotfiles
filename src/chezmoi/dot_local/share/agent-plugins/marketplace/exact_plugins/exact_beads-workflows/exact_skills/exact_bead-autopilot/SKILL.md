---
name: bead-autopilot
description: >-
  Run an autonomous multi-bead execution loop across ready Beads or an epic frontier.
  Use for unattended batch execution with bounded stop conditions and mobile progress summaries.
allowed-tools:
  - Bash(bd prime:*)
  - Bash(bd gate:*)
  - Bash(bd ready:*)
  - Bash(bd show:*)
  - Bash(bd update:*)
  - Bash(bd worktree:*)
  - Bash(bd create:*)
  - Bash(bd dep:*)
  - Bash(bd close:*)
  - Bash(bd remember:*)
  - Bash(bd recall:*)
  - Bash(bd merge-slot:*)
  - Bash(git worktree:*)
  - Bash(git status:*)
  - Bash(git add:*)
  - Bash(git commit:*)
  - Bash(git push:*)
  - Bash(gh pr create:*)
  - Agent
---

# Autonomous Beads loop

Drain ready, agent-actionable beads sequentially or in parallel until a stop condition triggers.
If Beads context is not loaded, run `bd prime`.

## Loop setup

- Accept an optional `<epic-id>` or `<max-beads>` budget (default to a bounded batch when unspecified).
- Record the loop objective, budget, and active epic in `bd remember` so compaction or restarts resume cleanly via `bd recall`.
- Follow `agent-workflows:delegating-tasks` (or `agent-workflows:sbx-orchestrator` for sandboxed workers) for general subagent orchestration.

## Execution cycle

1. Run `bd gate check` to resolve any satisfied external gates (`gh:pr`, `gh:run`, timers).
2. Query `bd ready --json` (filtered to `<epic-id>` if provided), skipping beads assigned to a human or labeled `human` / `needs-decision`.
3. Execute each selected bead using the `bead-delegate` lifecycle (`bd update --claim`, `bd worktree`, scoped subagent, verification, `bd close`).
4. Run independent beads in parallel worktrees only when their target files do not overlap; use `bd merge-slot` to serialize rebases and merges onto the target branch.

## Stop conditions

Stop the loop and report immediately when any condition occurs:

- The `bd ready` queue has no remaining agent-actionable beads.
- The `<max-beads>` budget or time/turn limit is reached.
- All remaining work is blocked on `human` gates (run `bead-hitl` to summarize them).
- A critical repository or CI invariant fails across multiple beads.

## Mobile batch summary

End with a compact roll-up:

- **Completed**: `<closed bead IDs and PR links>`
- **Blocked / HITL**: `<gate or human-decision bead IDs>`
- **Follow-ups**: `<newly filed discovered-from bead IDs>`
- **Remaining ready**: `<count of actionable beads still in bd ready>`
