---
name: feedback-loop
description: >-
  Use when a user reports a useful behavior, a failure, or a correction they want to carry forward from a skill or subagent.
  Also use to add, run, or compare evals for skills or subagents, or to diagnose and fix their behavior when authorized.
---

# Feedback loop

Apply the user's correction to the current task. For future work, identify the action to preserve or change and the result that would show it worked.

- If the user asks to capture feedback, add or reuse a case in the intended suite and keep the target guidance unchanged.
- If the user asks for a fix, reproduce the failure before changing the guidance.
- If the user only corrects the current task, propose a case when the problem could recur. Keep any edits within the requested scope.

If you have or need source evidence, use [source review](references/source-review.md).
Check which instructions actually reached the agent before deciding whether to change their wording or delivery.
Keep source history and its pointers in the diagnosis context. Pass only the abstract behavior and relevant uncertainty to a case author in a fresh context. Give the trial agent only the synthetic task inputs.

For a case, comparison, or authorized fix, use [eval design and trials](references/evals.md).
Use separate fresh contexts and matched settings for the current and candidate versions.
For a fix, show that the current version fails the intended check before you edit it. Make the smallest authorized change and require the candidate to pass. Treat runner errors as inconclusive.
If the behavior already passes, report that result and consider keeping the case to protect it.

If the feedback loop itself shows a failure that could recur, propose a synthetic regression case for this skill. Use the same process if the user authorizes adding the case or changing the skill. Do not automatically edit the workflow or export evidence.
