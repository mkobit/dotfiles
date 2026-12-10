# Author and review durable guidance

The parent uses [task delegation](../../delegating-tasks/SKILL.md) when the host supports it and the session permits it.
If delegation is unavailable, do the work that the session permits.
Give the author and reviewer the [writing rules](../SKILL.md).
For a review or a decision about adding guidance, limit both assignments to findings or a proposed patch unless the request authorizes edits.

## Author

Give the author the request, relevant session evidence, and the files it may read or edit.
When the request follows a failure or repeated work, check what the agent knew before it acted.
Identify the decision that needs to change and which fact, source, or harness control would change it.
Return the named draft files, a patch, or the reason existing guidance is sufficient.
Keep session evidence out of the draft.

## Independent reviewer

Start a new subagent after the author returns.
In Codex, use `fork_turns: "none"` or `fork_context: false`, as supported by the subagent tool.
In Claude Code, use `Agent` to start a new subagent. Do not use the [`fork` type](https://code.claude.com/docs/en/sub-agents.md#fork-the-current-conversation) or resume a previous agent.
The host can still load its usual project instructions.
If you cannot use a fresh subagent, report that independent review did not run.

Give the reviewer the task requirements, the draft package or diff, and the paths to applicable repository guidance and sources.
If there is no draft, give the reviewer the current guidance.
Exclude the authoring conversation, traces, notes, conclusions, and prior findings so the reviewer can judge the draft on its own.
Ask which decisions the text changes, whether the facts are correct and available in time, and whether they belong at that scope.
Ask for findings with source references and the smallest revision that fixes each issue.
If the request authorizes edits, the reviewer can revise only the named draft files after the author gives up ownership.

## Check the result

Run the project's checks for format, links, and package delivery as applicable.
For a change to a decision, replay a representative request with and without the change where possible.
Check which action the agent takes. Test skill selection separately if the change affects when the skill loads.
Report what the checks showed and what you could not verify.
