---
description: Create a Claude Code subagent.
argument-hint: "[optional initial context]"
---

Use [Claude Code subagent documentation](https://code.claude.com/docs/en/sub-agents) for fields and scope.
Use `agent-workflows:write-agent-context` for the instructions.
An omitted `tools` field inherits tools from the parent. Review tool access and `permissionMode` before saving.

Use `.claude/agents/<name>.md` for a project agent.
Use `~/.claude/agents/<name>.md` for a personal agent by default.
If a repository or overlay manages the agent, edit its source there.
To add a pinned upstream agent to these dotfiles, follow `src/ai/README.md` in
the dotfiles repository and register it in
`src/chezmoi/.chezmoidata/ai/agents.toml`.
Confirm the proposed path and content with the user before writing.
