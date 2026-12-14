# Claude Code configuration

Put user settings under `claude_code.settings`. `modify_settings.json` updates the managed settings. Leave `~/.claude.json` to Claude Code; it holds runtime state even if it caches a setting there.

Set `claude_code.installation_method` to `"direct_release"` to install the managed
Claude Code binary and launcher.
Chezmoi selects the configuration files separately through its ignore rules.
