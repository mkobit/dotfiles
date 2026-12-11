---
description: Create a Claude Code slash command or update an existing one.
argument-hint: "[optional initial context]"
---

Use [Claude Code skills](https://code.claude.com/docs/en/skills) for new slash commands.
Use `agent-workflows:write-agent-context` for the instructions. For skills managed by dotfiles, follow the owning repository's plugin rules.

For a legacy command update, preserve the command name and argument interface.
Use `.claude/commands/` for project commands and `src/chezmoi/dot_claude/commands/` for commands managed by these dotfiles.
Confirm the proposed path and content with the user before writing.
