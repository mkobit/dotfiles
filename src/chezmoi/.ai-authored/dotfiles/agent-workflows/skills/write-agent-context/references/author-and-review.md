# Author and review durable guidance

When the host supports subagents and the session permits delegation, the parent starts general-purpose native subagents directly with the assignments below.
Follow [task delegation](../../delegating-tasks/SKILL.md).
If delegation is unavailable, do the work that the session permits.
Give the author and reviewer the [writing rules](../SKILL.md).
For a review or a decision about adding guidance, limit both assignments to findings or a proposed patch unless the request authorizes edits.

## Author

Give the author the request, relevant session evidence, and the files it may read or edit.
When the request follows a failure or repeated work, check what the agent knew and which version of the relevant instructions it received before acting.
If an adequate rule did not reach the agent in time, recommend a change to how the agent receives or finds it.
If you cannot verify what the agent received, say so before attributing the failure to the wording.
Identify the decision that needs to change and which fact, source, or harness control would change it.
Before drafting a change to a decision, name the observable action or result that would show the change works.
Return the named draft files, a patch, or the reason existing guidance is sufficient.
For a proposed `AGENTS.md` change, return an unapplied patch because the host can load the draft file as instructions for the reviewer.
Keep session evidence out of the draft.

## Check current evidence

When current evidence could change what guidance you write or keep, check relevant public research and official documentation.
Start with the current documentation for the target model and harness.
Use [SkillsBench](https://arxiv.org/abs/2602.12670) for evidence about task-specific skills and [Evaluating AGENTS.md](https://arxiv.org/abs/2602.11988) for evidence about repository-wide instructions.
Look for newer evidence when these sources do not cover the question.
Compare the model, harness, and task in the source with the ones the rule needs to handle.
Use results from different settings to choose what to test on the target setup.
Describe gaps that could change the decision.
For this skill and the guidance it covers, make the smallest revision the evidence supports when the edit is in scope.
Otherwise, report a proposed revision or the reason to keep the current guidance.

## Independent reviewer

Start a new subagent after the author returns.
In Codex, use `fork_turns: "none"` or `fork_context: false`, as supported by the subagent tool.
In Claude Code, use `Agent` to start a new subagent.
Do not use the [`fork` type](https://code.claude.com/docs/en/sub-agents.md#fork-the-current-conversation) or resume a previous agent.
The host can still load its usual project instructions.
If a draft `AGENTS.md` is already in the worktree, pass its diff and start the reviewer where the host will not load that draft as instructions.

Give the reviewer the task requirements and resolved paths to the draft package or diff, the writing rules, and applicable repository guidance and sources.
If there is no draft, give the reviewer the current guidance.
Exclude the authoring conversation, traces, notes, conclusions, and prior findings so the reviewer can judge the draft on its own.
Ask which decisions the text changes, whether the facts are correct and available in time, and whether they belong at that scope.
Ask for findings with source references and the smallest revision that fixes each issue.
If the request authorizes edits, the reviewer can revise only the named draft files after the author gives up ownership.
Wait for the reviewer's result before you mark the review complete.
Report an incomplete review if you cannot start the reviewer as specified, it times out, or it does not read a required input.

## Check the result

Run the project's checks for format, links, and package delivery as applicable.
For a change to a decision, follow the [matched comparison method](https://agentskills.io/skill-creation/evaluating-skills) where possible.
Use the current guidance as the baseline, or use no skill as the baseline for a new skill.
Run the same representative request in separate fresh sessions with the baseline and proposed guidance.
Keep the model, harness, and task inputs the same apart from the guidance under test.
Verify which guidance each run received and compare its actual action or result with the expected one.
Repeat the comparison if variation could change the decision.
If both versions meet the expectation, keep the baseline unless the change has another verified benefit.
If the change affects when a skill loads, test selection separately with requests that should load it and similar requests that should not.
Record the case, comparison settings, and observed result with the proposed revision so a future editor can repeat the check.
Report what the checks showed and what you could not verify.
