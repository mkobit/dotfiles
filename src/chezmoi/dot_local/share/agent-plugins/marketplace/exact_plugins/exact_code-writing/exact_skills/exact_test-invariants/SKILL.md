---
name: test-invariants
description: Agree on observable test outcomes before writing tests for ambiguous or high-risk behavior, or when the user requests a review of test cases.
---

# Test invariants

Use public signatures, data types, and domain documentation to define expected behavior.
A public signature can be a stub.
Derive literal expected outcomes from the contract and identify the production failure each case detects.

Present a draft contract and invariant table:

| Case / input | Expected observable outcome | Collection / state inspector | Excluded tautology or internal detail |
| --- | --- | --- | --- |

Mark unresolved outcomes and ask the user for decisions or edits.
Get the user's approval before writing tests, then pass the approved table to the `black-box-testing` skill.

See [the invariant checklist and examples](references/invariant-checklist-and-examples.md) for cases to consider.
