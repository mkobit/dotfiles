---
name: write-agent-context
description: Write or review instructions for agents, including SKILL.md, AGENTS.md, CLAUDE.md, GEMINI.md, and system or workspace prompts.
---

# Write agent context

Assume the model can reason, inspect files, and choose an approach.
Add knowledge that changes its decisions, such as local conventions, where to find the source of truth, and tool limits it cannot infer.

For a skill, use the description to say what the skill does and when it applies.
Keep the body focused on the outcome, the decisions that matter, and the references to consult when needed.
Use examples when they clarify a choice.

Require a format, tool, or step order only for a concrete reason, such as a consumer contract, user requirement, safety limit, or known failure.
State the reason near the requirement.
Remove generic advice and rules that another source already enforces.
If the value of an instruction is unclear, try a representative task with and without it.
