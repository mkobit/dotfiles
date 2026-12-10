---
name: write-agent-context
description: Write, review, or trim instructions for agents.
---

# Write agent context

Keep facts the agent cannot reliably infer and that change a decision: local constraints, approval gates, sources of truth, and tool quirks.
Remove generic advice and duplicate rules. Give each rule one owner.
Keep root files short. Put task rules in the skill that handles the task, and link to a reference for rare cases.
Keep a rule at the point where the agent needs it. Verify that the intended sessions receive it after a move.

Require a tool, format, or order only to meet a specific contract, user requirement, or safety limit, or to prevent a known failure. State the reason near the rule.

Use a skill description to say when to load it. Preserve discovery and grouping metadata in fields the host supports.
