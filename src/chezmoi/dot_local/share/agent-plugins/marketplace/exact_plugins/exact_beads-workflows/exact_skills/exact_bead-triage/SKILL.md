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

Review requests are read-only.
Change issues or dependencies only when the user requests cleanup, and stay within the requested scope.

Use `bd prime` if Beads context is missing.
Use `bd doctor` or `bd lint` to investigate structural or metadata problems.
Treat `bd find-duplicates` results as candidates.
Compare scope and dependency links before recommending or using `bd supersede`.
Check `bd ready` for work that can start too early because a prerequisite is missing.
Confirm which issue waits for the other before adding a dependency.
Use `bead-taxonomy` when a proposed split or label depends on the project's issue taxonomy.

Report proposed or applied changes with issue IDs and reasons.
