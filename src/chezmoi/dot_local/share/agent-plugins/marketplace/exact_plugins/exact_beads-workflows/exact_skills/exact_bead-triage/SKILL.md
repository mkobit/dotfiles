---
name: bead-triage
description: >-
  Audit and clean a Beads backlog, promote discovered-from items, and route repeatable workflows to formulas or wisps.
  Use for periodic backlog hygiene and project workflow standardization.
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

1. Run `bd doctor` and `bd lint` to surface structural or metadata issues.
2. Run `bd find-duplicates` to merge or `bd supersede` redundant beads.
3. Review open `discovery` / `discovered-from` beads:
   - Link missing `blocks` or `parent-child` edges.
   - Apply `bead-taxonomy` labels (`agent-ready` vs `human`).
   - Defer stale low-priority items with `bd defer`.
4. Split oversized beads into an `epic` with single-PR leaf beads per `bead-taxonomy`.

## Formulas and wisps

- When the same multi-bead pattern repeats across tasks (for example, release cuts, dependency upgrades, or new module scaffolding), recommend capturing it as a `bd formula` instantiated via `bd cook` / `bd mol`.
- Route one-off investigations or transient CI-fix hypotheses into ephemeral wisps rather than cluttering the main backlog.

## Output

Summarize counts of merged duplicates, deferred items, split epics, and newly `agent-ready` beads.
