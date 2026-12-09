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
  - Bash(bd formula:*)
  - Bash(bd cook:*)
  - Bash(bd mol:*)
---

# Beads backlog triage

Keep the `bd ready` frontier clean, deduplicated, and aligned with the project's taxonomy.
If Beads context is not loaded, run `bd prime`.

## Hygiene pass

1. Run `bd doctor` and `bd lint` to find structural or metadata issues.
2. Use `bd find-duplicates` to find candidates.
   Compare their scope and dependencies before recommending `bd supersede`.
3. Review open discoveries for missing dependency links, outdated priority, and unclear ownership.
   Use `bead-taxonomy` to recommend labels and to identify oversized issues that need smaller leaves.
4. For a review, report the proposed changes with issue IDs and reasons.
   When the user requests cleanup, apply the requested changes and report the results.

## Formulas and wisps

- When the same multi-bead pattern repeats across tasks (for example, release cuts, dependency upgrades, or new module scaffolding), recommend capturing it as a `bd formula` instantiated via `bd cook` / `bd mol`.
- Route one-off investigations or transient CI-fix hypotheses into ephemeral wisps rather than cluttering the main backlog.

## Output

Report the proposed or applied changes with issue IDs and the reason for each change.
