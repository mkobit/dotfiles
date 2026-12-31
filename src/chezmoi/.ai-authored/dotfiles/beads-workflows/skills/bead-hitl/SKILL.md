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

Stop work on the issue and attach a `human` gate or the `needs-decision` label if an in-scope decision meets one of these conditions:

- A breaking API, schema, or data migration outside the issue spec.
- A security, authentication, credential, or permission change.
- Ambiguous acceptance criteria with multiple valid designs.
- Repeated check failures after bounded retries.
For an out-of-scope decision, file a `discovered-from` issue with the `human` label.
Use `gh:run` or `gh:pr` gates for CI or PR waits.

Find decisions with `bd gate list --json`, `bd blocked --json`, and `bd list --json`.
Give the gate or issue ID with the choice it blocks. Keep separate gates on one issue distinct.

Apply only an explicit decision that identifies the issue and choice.
Confirm that it is still pending and record the decision on the issue before running `bd gate resolve <gate-id>`.
For a label-only decision, clear the label when the reply authorizes work to resume.
