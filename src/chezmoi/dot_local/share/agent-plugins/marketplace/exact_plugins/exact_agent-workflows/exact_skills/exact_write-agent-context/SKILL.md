---
name: write-agent-context
description: Write, review, or trim instructions for agents.
---

# Write agent context

**If removing a rule would change no decision, delete it.**
Keep facts the intended agent cannot reliably infer: local constraints, approval gates, sources of truth, and tool limits.
Assume the model can reason and choose an approach. Do not teach generic habits or repeat rules another source enforces.

Give each rule one owner. Keep a rule in the root only if an agent needs it before it knows which skill to load.
Put task rules in the relevant skill and rare details in a linked reference.
Require a tool, format, or order only for a concrete contract, user requirement, safety limit, or observed failure. Give the reason next to the rule.
When you move a rule, verify that the sessions that need it can still reach it.
Use skill descriptions to say when to load the skill. Keep discovery and grouping in supported metadata.

## Recheck what earns a place

When you revisit guidance after a model or tool change, a failure, or user feedback, ask what decision would change without the rule.
For a workaround, check the current target host with a representative request or a small safe probe when possible. State what you could not verify.
Scope the workaround to the affected host or version if the evidence supports that scope. Keep the symptom or reason that will tell a future editor when to retest it.
Remove a workaround when evidence shows it is no longer needed. Model improvements alone do not change a policy or approval gate.

Apply new user feedback to the current task. When the user establishes a durable preference or constraint, update its existing owner if the edit is in scope. Keep one-time directions in the task.
Repeated friction is a reason to check the rule and its delivery before you add more text.
