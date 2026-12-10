---
name: bead-taxonomy
description: >-
  Define or review Beads issue types, labels, and ownership rules.
  Use when setting up a project's Beads taxonomy or splitting an epic into linked issues.
allowed-tools:
  - Bash(bd prime:*)
  - Bash(bd stats:*)
  - Bash(bd list:*)
  - Bash(bd types:*)
  - Bash(bd statuses:*)
  - Bash(bd create:*)
  - Bash(bd update:*)
  - Bash(bd dep:*)
  - Bash(bd remember:*)
---

# Beads taxonomy and scoping

## Use the project's conventions

Run `bd prime` if Beads context is missing.
Check `AGENTS.md`, `.beads/` configuration, and existing issues for local types, labels, and ownership rules.
Use `bd stats --json`, `bd list --json`, `bd types`, or `bd statuses` when you need to check current usage.
Reuse established labels and prefixes.

If the project needs a new label, choose one that changes how work is selected or routed.
For example, a project might use `agent-ready` for work an agent can verify without human input, `needs-decision` for a human gate, or `blocked-external` for an outside dependency.

## Split an epic into issues

- Use `parent-child` links to group issues under the epic.
  Add a `blocks` link only when one issue must finish before another can start.
- Give each leaf issue a clear result, a bounded scope, and a way to verify completion.
  Link final verification or human approval when it gates the milestone.
- Use `discovered-from` to link a new follow-up issue to the issue where it was found.
  Use a wisp for short-lived investigation work that does not belong in the durable backlog.

Follow local rules for who can claim, close, or create issues.
If a delegate cannot create a follow-up, give the coordinator the source issue ID and the finding.
