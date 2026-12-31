# Invariant examples

Use these examples to identify decisions that a type or signature cannot settle.

| Decision | Example |
| --- | --- |
| Conservation and ordering | Split 1000 cents into 334, 333, and 333. Decide who gets the extra cent and whether order matters. |
| Repeat request | Submit the same key for a paid order. Decide whether to return the first receipt and require exactly one ledger entry. |
| Transition and rejection | Cancel a completed order. Decide which error the caller receives and which state must stay the same. |

Check values at the point where the rule changes, including zero, empty input, or a missing value where relevant.
