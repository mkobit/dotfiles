---
name: bead-delegate
description: >-
  Execute a single Beads issue end-to-end in an isolated worktree via a delegated subagent.
  Use for autonomous, mobile-first execution with an optional bead ID.
allowed-tools:
  - Bash(bd prime:*)
  - Bash(bd ready:*)
  - Bash(bd show:*)
  - Bash(bd gate:*)
  - Bash(bd update:*)
  - Bash(bd worktree:*)
  - Bash(bd create:*)
  - Bash(bd dep:*)
  - Bash(bd close:*)
  - Bash(git worktree:*)
  - Bash(git status:*)
  - Bash(git add:*)
  - Bash(git commit:*)
  - Bash(git push:*)
  - Bash(gh pr create:*)
  - Agent
---

# Delegate a bead

Execute one bead autonomously to completion with minimal interruption.
If Beads context is not loaded, run `bd prime`.

## Target selection

- If `<bead-id>` is provided, target that bead.
- Otherwise, run `bd ready --json` and select one highest-priority, unblocked, agent-actionable bead.
- Skip beads that are gated, assigned to a human, or labeled `human` / `needs-decision`.
- If no actionable bead exists, stop and report why.

## Lifecycle

### 1. Context and claim

- Load the bead spec and dependencies with `bd show <id> --json`.
- Verify gates are clear (check `bd gate check` if applicable) before starting work.
- Claim the bead immediately with `bd update <id> --claim` so parallel agents do not collide.

### 2. Isolation

- Allocate a dedicated worktree (prefer `bd worktree create` or the repo's worktree convention such as `.worktrees/<id>`) on a branch named after `<id>` so the main working tree stays untouched.
- Delegate implementation and verification to one focused subagent operating inside that worktree (follow `agent-workflows:delegating-tasks` when available for subagent scoping, review, and authority boundaries).
- Pass the subagent the bead spec, acceptance criteria, worktree path, and relevant repository constraints.
- Keep branch publishing, PR creation, and final bead closure with the coordinator unless repo rules grant them to the worker.

### 3. Scope discipline and follow-up filing

- Keep the subagent strictly scoped to the claimed bead.
- When out-of-scope bugs, refactors, or human decisions appear, do not expand or block the current bead unless it cannot proceed without them.
- File each out-of-scope item as a new bead linked with `discovered-from` and label human-required items `human` / `needs-decision`.

### 4. Verification, resolution, and cleanup

- Require passing acceptance criteria (tests, linters, and build checks) before closing the bead.
- Resolve the worktree output according to repository authority: commit and push the branch, open a PR if permitted, or leave a clean ready branch.
- Close the bead with `bd close <id> --reason "<summary>"` only after verification passes.
- If blocked on a human decision, leave the bead open, attach a `human` gate (for `bead-hitl`), and state what input is needed.
- Remove the temporary worktree (via `bd worktree remove` or `git worktree remove`) once changes are safely committed and pushed (or preserved on a local branch if push is not authorized).

## Mobile summary

End with a compact, scannable report:

- **Bead**: `<id>` — `<outcome: closed | blocked | ready-for-review>`
- **Checks**: `<pass/fail summary and exact scope>`
- **Delivery**: `<branch name or PR URL>`
- **Follow-ups**: `<newly filed discovered-from or human-action bead IDs, or none>`
- **Unblocked**: `<downstream bead IDs now ready, or none>`
