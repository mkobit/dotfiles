---
name: test-invariants
description: Agree on observable test outcomes before writing tests for ambiguous or high-risk behavior, or when the user requests a review of test cases.
---

# Test invariants

Use the public contract, including a stub if implementation is pending, to propose concrete inputs and expected observable outcomes.
Name the production failure that each case can detect.
Get the user's approval of unresolved contract choices and the proposed outcomes before writing tests. Pass the approved outcomes to `black-box-testing`.

See [invariant examples](references/invariant-checklist-and-examples.md) for boundary cases and state transitions.
