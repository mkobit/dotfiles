---
description: Create a Claude Code hook.
argument-hint: "[optional initial context]"
---

Use the [Claude Code hooks reference](https://code.claude.com/docs/en/hooks) to choose an event, matcher, and hook type.
Use the narrowest matcher that covers the requested event. A hook can run without another user prompt.

For a hook managed by these dotfiles, declare it under `claude_code.settings.hooks` in Chezmoi data.
A declared event array can replace the corresponding live array. Check existing hooks for that event before changing it.
Use `$CLAUDE_PROJECT_DIR` for scripts relative to a project when the selected hook supports it.

Confirm the hook's scope, trigger, and action with the user before writing.
After authorized deployment, use `/hooks` to check registration.
