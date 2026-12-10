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

# Delegate a bead

Run `bd prime` if Beads context is missing.

## Select and claim

Use the supplied issue ID.
If none is supplied, select the highest-priority issue that an agent can handle from `bd ready --json --exclude-type epic,gate --exclude-label human,needs-decision`.
Read the issue and its dependencies with `bd show <id> --json` and check its gates with `bd gate list <id> --json`.
Skip issues that are not ready, have a pending gate, are assigned to a human, or have the `human` or `needs-decision` label.

Claim the issue with `bd update <id> --claim` before creating a worktree.
If the claim fails, read the issue again and stop work on it.
Check for a recorded branch or PR so you can resume delivery or verify that delivery is complete.

## Delegate

Create a dedicated worktree on a branch named for the issue ID.
Follow the repository's convention or use `bd worktree create`.
Follow `agent-workflows:delegating-tasks` when available and give one subagent the issue scope, acceptance criteria, worktree path, and relevant repository rules.
The coordinator owns branch publishing, PR creation, and issue closure unless repository rules grant that authority to the worker.

File work outside the issue's scope as separate beads with `discovered-from` links.
Use `human` or `needs-decision` for follow-ups that require human action.

## Deliver

Verify the acceptance criteria and complete the required delivery within repository authority before running `bd close <id> --reason "<summary>"`.
If a required review or merge is pending, leave the issue open and record the delivery link and pending condition.
Use a `gh:pr` gate for a required PR merge or a `human` gate for a required human decision.
Reuse an existing gate for the same condition.

For incomplete work, record the blocker, check results, and where to resume before you release your own claim with `bd unclaim <id>`.
Use the repository's recovery procedure for a stale claim.
Remove the worktree only after you preserve its changes on a branch and confirm that it is clean.

Report the issue ID, outcome, checks, delivery, and any follow-up issues.
