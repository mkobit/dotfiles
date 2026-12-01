---
name: bead-hitl
description: >-
  Batch open human gates and decision beads into a mobile-first digest and apply resolutions.
  Use for async human-in-the-loop checkpoints and unblocking downstream Beads work.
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

1. Query `bd gate list --json` (filtering open `human` gates), `bd blocked --json`, and `bd list --json` for open `human` or `needs-decision` items.
2. Group items by impact (highest downstream unblocked count first).
3. Present one numbered mobile digest with:
   - **Item**: `<id>` — `<one-line question>`
   - **Unblocks**: `<downstream bead IDs or epic>`
   - **Options**: `<2-3 concise choices>`
   - **Recommendation**: `<suggested choice and reason>`

## Applying replies

When the user replies (for example, `"1A, 2: skip"`):

- Resolve approved gates with `bd gate resolve <gate-id>` and record the decision on the target bead (`bd comment` or `bd update`).
- Defer declined or postponed items with `bd defer <id>` or close them as instructed.
- Report newly unblocked beads from `bd ready --json`.
