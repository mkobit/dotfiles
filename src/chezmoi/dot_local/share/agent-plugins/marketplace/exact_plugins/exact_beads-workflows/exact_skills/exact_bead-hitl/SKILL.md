---
name: bead-hitl
description: >-
  Review pending human gates and decision issues in Beads, or apply explicit user decisions to those items.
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

# Human-in-the-loop Beads triage

Batch pending human decisions into one scannable digest so downstream work unblocks in a single reply.
If Beads context is not loaded, run `bd prime`.

## Escalation thresholds

Autonomous agents must stop and attach a `human` gate (or label `needs-decision`) when encountering:

- Breaking public API, schema, or data-migration changes not covered by the bead spec.
- Security, authentication, credential, or permission-boundary changes.
- Ambiguous acceptance criteria where multiple valid designs exist.
- Repeated check failures after bounded retries within the bead scope.

When an out-of-scope decision appears, file a `discovered-from` bead labeled `human` instead of blocking the current bead.
For CI or PR waits, use `gh:run` or `gh:pr` gates rather than polling.

## Digest generation

1. Query open `human` gates, blocked issues, and issues labeled `human` or `needs-decision` with `bd gate list --json`, `bd blocked --json`, and `bd list --json`.
   Group duplicate results for the same decision.
   Keep distinct gates on the same issue separate.
2. Group items by impact (highest downstream unblocked count first).
3. Present one mobile digest with:
   - **Item**: `<gate ID or issue ID>` and the question
   - **Unblocks**: `<downstream bead IDs or epic>`
   - **Options**: `<2-3 concise choices>`
   - **Recommendation**: `<suggested choice and reason>`

## Applying replies

Use the stable ID in the reply, such as `"bd-abc: option A"`.
If the target or option is unclear, ask the user before changing it.

- Re-read the item and verify that the decision is still pending.
- Record the decision on the affected issue before resolving an approved gate with `bd gate resolve <gate-id>`.
  For a label-only decision, clear the decision label when the reply authorizes work to resume.
- Defer or close an issue when the reply requests that action.
- Report newly unblocked beads from `bd ready --json`.
