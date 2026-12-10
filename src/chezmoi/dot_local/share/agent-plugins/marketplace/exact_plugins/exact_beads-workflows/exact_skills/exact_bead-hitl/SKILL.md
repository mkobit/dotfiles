---
name: bead-hitl
description: >-
  Review Beads issues that need a human decision, or record and apply explicit decisions about those issues.
allowed-tools:
  - Bash(bd prime:*)
  - Bash(bd gate:*)
  - Bash(bd blocked:*)
  - Bash(bd list:*)
  - Bash(bd ready:*)
  - Bash(bd comment:*)
  - Bash(bd update:*)
  - Bash(bd defer:*)
  - Bash(bd close:*)
  - Bash(bd create:*)
  - Bash(bd dep:*)
---

# Human decisions in Beads

If Beads context is not loaded, run `bd prime`.

## Escalation thresholds

Autonomous agents must stop and attach a `human` gate (or label `needs-decision`) when encountering:

- Breaking public API, schema, or data-migration changes not covered by the bead spec.
- Security, authentication, credential, or permission-boundary changes.
- Ambiguous acceptance criteria where multiple valid designs exist.
- Repeated check failures after bounded retries within the bead scope.

When an out-of-scope decision appears, file a `discovered-from` bead labeled `human` instead of blocking the current bead.
For CI or PR waits, use `gh:run` or `gh:pr` gates rather than polling.

## Review pending decisions

Use `bd gate list --json`, `bd blocked --json`, and `bd list --json` to find open `human` gates, blocked issues, and issues labeled `human` or `needs-decision`.
Combine results for the same decision.
Keep distinct gates on the same issue separate.
Give each question with its gate or issue ID, the work it blocks, and the available choices.

## Applying replies

Apply only explicit user decisions.
Use the gate or issue ID to identify the item.
If the item or choice is unclear, ask the user before changing it.

- Re-read the item and verify that the decision is still pending.
- Record the decision on the affected issue before resolving an approved gate with `bd gate resolve <gate-id>`.
  For a label-only decision, clear the decision label when the reply authorizes work to resume.
- Defer or close an issue when the reply requests that action.
- Report newly unblocked beads from `bd ready --json`.
