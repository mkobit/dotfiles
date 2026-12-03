---
name: bead-delegate
description: >-
  Execute one Beads issue through a subagent in an isolated worktree when the user requests implementation.
  Use the supplied issue ID or select one ready issue.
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

# Delegate a bead

Execute one bead autonomously to completion with minimal interruption.
If Beads context is not loaded, run `bd prime`.

## Target selection

- If `<bead-id>` is provided, target that bead.
- Otherwise, run `bd ready --json --exclude-type epic,gate --exclude-label human,needs-decision` and select one highest-priority, agent-actionable issue.
- Skip beads that are gated, assigned to a human, or labeled `human` / `needs-decision`.
- If no actionable bead exists, stop and report why.

## Lifecycle

### 1. Context and claim

- Load the bead spec and dependencies with `bd show <id> --json`.
- Verify the issue is ready and inspect its gates with `bd gate list <id> --json`.
- Claim the issue with `bd update <id> --claim` before creating a worktree.
  If the claim fails, re-read the issue and stop work on it.
- Check for a recorded branch or PR before starting implementation.
  Resume from that delivery or close the issue if its recorded checks and delivery satisfy the completion criteria.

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
- Close the issue with `bd close <id> --reason "<summary>"` after verification and the required delivery step.
- If completion requires a PR merge or other pending review, leave the issue open and record the delivery link and pending condition.
  Attach a `gh:pr` gate for a required PR merge or a `human` gate for a required human decision.
  Reuse an existing gate for the same condition.
- Before ending incomplete work, record the blocker or failure, check results, and where to resume.
  Release your own claim with `bd unclaim <id>`.
  Follow the project's claim recovery procedure if a crash left a stale claim.
- Remove the temporary worktree after you preserve its changes on a branch and verify the worktree is clean.

## Mobile summary

End with a compact, scannable report:

- **Bead**: `<id>` — `<outcome: closed | blocked | ready-for-review>`
- **Checks**: `<pass/fail summary and exact scope>`
- **Delivery**: `<branch name or PR URL>`
- **Follow-ups**: `<newly filed discovered-from or human-action bead IDs, or none>`
- **Unblocked**: `<downstream bead IDs now ready, or none>`
