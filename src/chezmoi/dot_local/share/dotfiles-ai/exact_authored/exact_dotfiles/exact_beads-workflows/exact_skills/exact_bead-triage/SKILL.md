---
name: bead-triage
description: >-
  Review a Beads backlog for duplicates, stale issues, missing dependencies, and oversized work.
  Apply backlog changes when the user requests cleanup.
allowed-tools:
  - Bash(bd prime:*)
  - Bash(bd doctor:*)
  - Bash(bd lint:*)
  - Bash(bd find-duplicates:*)
  - Bash(bd supersede:*)
  - Bash(bd list:*)
  - Bash(bd ready:*)
  - Bash(bd dep:*)
  - Bash(bd update:*)
  - Bash(bd defer:*)
---

# Beads backlog triage

Review requests are read-only. Change issues or dependencies only within a cleanup request.

`bd find-duplicates` returns candidates. Compare scope and dependency links before using `bd supersede`.
`bd find-duplicates` compares only issues, so also check open PRs and recent commits for work that already covers an issue, and link it.
Check `bd ready` for issues that can start before a prerequisite.
Use `bead-taxonomy` for project-specific splits or label changes.
