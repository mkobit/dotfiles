# Author and review durable guidance

When the host supports subagents and the session permits delegation, the parent starts general-purpose native subagents directly with the assignments below.
Follow [task delegation](../../delegating-tasks/SKILL.md).
If delegation is unavailable, do the work that the session permits.
Give the author and reviewer the [writing rules](../SKILL.md).
For a review or a decision about adding guidance, limit both assignments to findings or a proposed patch unless the request authorizes edits.

## Author

Give the author the request, relevant session evidence, and the files it may read or edit.
When the request follows a failure or repeated work, check what the agent knew before it acted.
Identify the decision that needs to change and which fact, source, or harness control would change it.
Return the named draft files, a patch, or the reason existing guidance is sufficient.
For a proposed `AGENTS.md` change, return an unapplied patch because the host can load the draft file as instructions for the reviewer.
Keep session evidence out of the draft.

## Independent reviewer

Start a new subagent after the author returns.
In Codex, use `fork_turns: "none"` or `fork_context: false`, as supported by the subagent tool.
In Claude Code, use `Agent` to start a new subagent. Do not use the [`fork` type](https://code.claude.com/docs/en/sub-agents.md#fork-the-current-conversation) or resume a previous agent.
The host can still load its usual project instructions.
If a draft `AGENTS.md` is already in the worktree, pass its diff and start the reviewer where the host will not load that draft as instructions.

Give the reviewer the task requirements and resolved paths to the draft package or diff, the writing rules, and applicable repository guidance and sources.
If there is no draft, give the reviewer the current guidance.
Exclude the authoring conversation, traces, notes, conclusions, and prior findings so the reviewer can judge the draft on its own.
Ask which decisions the text changes, whether the facts are correct and available in time, and whether they belong at that scope.
For a skill, ask the reviewer which details needed for only one case can move to a linked reference.
Ask which decision and facts must stay in `SKILL.md` so the agent opens the reference in time.
Ask for findings with source references and the smallest revision that fixes each issue.
If the request authorizes edits, the reviewer can revise only the named draft files after the author gives up ownership.
Wait for the reviewer's result before you mark the review complete.
Report an incomplete review if you cannot start the reviewer as specified, it times out, or it does not read a required input.

## Check the result

Run the project's checks for format, links, and package delivery as applicable.
For a change to a decision, replay a representative request with and without the change where possible.
Check which action the agent takes. Test skill selection separately if the change affects when the skill loads.
Report what the checks showed and what you could not verify.
