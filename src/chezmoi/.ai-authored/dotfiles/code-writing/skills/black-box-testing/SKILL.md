---
name: black-box-testing
description: Write or extend automated tests that verify observable behavior from public contracts without copying private implementation logic.
---

# Black-box testing

Use literal expected values derived from the public contract.
See [data tables and inspectors](references/data-tables-and-inspectors.md) for cases that compare collections or check several inputs.

When delegation is permitted, use a fresh context for a new contract, a new module, or an invariant with multiple cases.
See [test isolation](references/handoff-and-isolation.md) for how to share declarations without sharing implementation.
If fresh context is unavailable, report the limit on independent verification.
Extend existing public-contract tests directly when they already establish the contract.
