---
description: Create a Claude Code subagent.
argument-hint: "[optional initial context]"
---

Use [Claude Code subagent documentation](https://code.claude.com/docs/en/sub-agents) for fields and scope.
Use `agent-workflows:write-agent-context` for the instructions.
An omitted `tools` field inherits tools from the parent. Review tool access and `permissionMode` before saving.

Use `.claude/agents/<name>.md` for a project agent.
For an agent managed by these dotfiles, edit `src/chezmoi/dot_claude/agents/<name>.md` in the repository that owns it.
Confirm the proposed path and content with the user before writing.
