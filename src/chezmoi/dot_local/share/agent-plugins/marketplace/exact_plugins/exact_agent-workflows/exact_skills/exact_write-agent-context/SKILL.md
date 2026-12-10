---
name: write-agent-context
description: Write or review agent guidance to capture facts and constraints that change the agent's decisions.
---

# Write agent context

Apply this guidance to all agent-authored instructions, including skills, repository context, workspace and system prompts, and orchestrator and handoff prompts.

Assume the agent can reason, inspect files, and choose an approach.
Add facts that change a decision and that the agent cannot easily infer, such as local conventions, where to find the source of truth, and tool limits.
Remove generic advice and rules that another source already enforces.

Require a format, tool, or step order only when a specific contract, user requirement, safety limit, or known failure makes it necessary.
State the reason near the requirement.

Use a skill's description to say what it does and when it applies.
Put optional tags or grouping in metadata that the host supports, outside the model-facing description.
Keep existing host metadata unless there is a specific reason to change it.
