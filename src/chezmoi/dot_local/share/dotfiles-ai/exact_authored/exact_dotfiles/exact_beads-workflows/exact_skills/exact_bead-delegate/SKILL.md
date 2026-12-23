---
name: bead-delegate
description: >-
  Implement one Beads issue through a subagent in an isolated worktree when the user requests implementation.
  Accepts a Beads issue ID or selects one ready issue.
allowed-tools:
  - Bash(bd prime:*)
  - Bash(bd ready:*)
  - Bash(bd show:*)
  - Bash(bd gate:*)
  - Bash(bd update:*)
  - Bash(bd unclaim:*)
  - Bash(bd worktree:*)
  - Bash(bd create:*)
  - Bash(bd dep:*)
  - Bash(bd close:*)
  - Bash(git worktree:*)
  - Bash(git status:*)
  - Bash(git add:*)
  - Bash(git commit:*)
  - Agent
---

# Delegate a Beads issue

If Beads context is missing, run `bd prime`.
Use the supplied ID or select the highest-priority eligible issue from `bd ready --json --exclude-type epic,gate --exclude-label human,needs-decision`.
Check readiness even when the user supplies an ID. Skip issues that are not ready, have a pending gate, are assigned to a human, or match the excluded types or labels.
Use `bd show <id> --json` and `bd gate list <id> --json` to inspect the issue and its gates.

Claim with `bd update <id> --claim` before creating a worktree. If the claim fails, stop work on the issue.
Check for an existing branch or PR before starting new work.
Use a dedicated worktree with a branch named for the issue ID, subject to repository naming rules.
Use `agent-workflows:delegating-tasks`. The coordinator owns publication, PR creation, and closure unless the repository gives that authority to the worker.
Link out-of-scope work with `discovered-from` and use `bead-hitl` for decisions.

Run `bd close <id> --reason "<summary>"` only after verification and required delivery.
If delivery is pending, leave the issue open and attach the delivery link and condition.
Reuse an existing gate, or use `gh:pr` for a required merge and `human` for a required decision.
Before releasing your own claim with `bd unclaim <id>`, record the blocker and where to resume. Use the repository's procedure for stale claims.
Remove the worktree only after its changes are on a branch and it is clean.
