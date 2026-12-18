---
name: write-agent-context
description: >-
  Write or review skills, AGENTS.md files, and reusable subagent or handoff prompts.
  Also use when asked to draft or review a specific agent prompt or assess whether new guidance is needed.
---

# Write agent context

Let the model reason and choose how to work.
Let the harness run its workflow and enforce its controls.
**Write only what the agent needs to know and cannot reliably discover before it acts.**
That includes local rules, business practices, lasting user preferences, and non-obvious tool or access limits.
A pointer to the source of truth can be enough.
Delete a rule if it changes no decision, repeats a control the harness already enforces, or tells the model how to do work it can do on its own.
If nothing qualifies for a skill, do not create it.

Use the request, session evidence, and current sources to make routine decisions.
Ask the user only if a missing answer would change what the guidance requires or when it applies, or if the next action still needs approval.

Give each rule one owner.
Keep a rule in the root only if narrower guidance cannot reach every task that needs it in time.
Put task rules in the relevant skill.
When you write or revise a skill, move details needed only in specific cases to linked references.
In `SKILL.md`, keep each link, the condition for opening the reference, and any facts the agent needs before opening it.
Keep a procedure only where an order, tool, or format protects a requirement the agent cannot infer.
Give the reason next to the rule.
When you move a rule, verify that the sessions that need it can still reach it.
Reuse an existing skill when the same requests should load it.
Use skill descriptions to say when to load the skill.
Keep discovery and grouping in supported metadata.

For a routine assignment, use [task delegation](../delegating-tasks/SKILL.md).
Give the worker the instructions it needs for the task.
Include this writing skill in the assignment only when the worker is writing or reviewing agent guidance.

## Recheck what earns a place

When you revisit guidance after a model or tool change, a failure, or user feedback, ask what decision would change without the rule.
When current research could change the answer, [check whether the evidence applies](references/author-and-review.md#check-current-evidence), including for this skill.
For a workaround, check the current target host with a representative request or a small safe probe when possible.
State what you could not verify.
Scope the workaround to the affected host or version if the evidence supports that scope.
Keep the symptom or reason that will tell a future editor when to retest it.
Remove a workaround when the model or harness handles it reliably.
Keep actual policies and approval gates available where they change the decision.

Apply new user feedback to the current task.
When the user establishes a durable preference or constraint, update its existing owner if the edit is in scope.
Keep one-time directions in the task.
Repeated friction is a reason to check the rule and its delivery before you add more text.

## Review durable guidance

Use [authoring and independent review](references/author-and-review.md) when you decide whether to add a skill or when you write or review durable instructions in a skill, an `AGENTS.md` file, or a reusable prompt.
