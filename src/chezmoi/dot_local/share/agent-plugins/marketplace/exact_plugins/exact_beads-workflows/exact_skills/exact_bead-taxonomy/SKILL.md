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

Follow the types, labels, prefixes, and ownership rules in the repository's `AGENTS.md` and `.beads/` configuration.
Add a label only if it changes issue selection or routing.

Use `parent-child` to group issues within an epic. Use `blocks` when one issue must finish before another can start.
Use `discovered-from` to link a follow-up to its source issue. Use a wisp for short investigations that do not belong in the backlog.
