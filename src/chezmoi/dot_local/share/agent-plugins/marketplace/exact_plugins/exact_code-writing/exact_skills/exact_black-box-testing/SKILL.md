---
name: black-box-testing
description: Write or extend automated tests that verify observable behavior from public contracts without copying private implementation logic.
---

# Black-box testing

Derive expected values from public signatures, documented behavior, and business invariants.
Use literal expectations, parameterized cases, and collection inspectors where they make the expected behavior clear.
Use real collaborators by default and mock slow or external boundaries when needed.
Assert on observable outcomes and contract guarantees.

Use a fresh-context test author for new contracts, new modules, or business invariants with multiple cases when delegation is permitted.
Follow the [handoff and isolation protocol](references/handoff-and-isolation.md) to share public evidence, restrict reads, and verify coverage without exposing implementation bodies.
If fresh context is unavailable, report the limit and do not claim independent verification.
Extend established public-contract tests inline when their assertions and inputs already show how to cover the new case.

See [data tables and inspectors](references/data-tables-and-inspectors.md) for examples and mutation checks.
