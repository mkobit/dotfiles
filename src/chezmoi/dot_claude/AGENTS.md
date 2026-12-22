# Claude Code configuration

Put user settings under `claude_code.settings`. `modify_settings.json` updates the managed settings. Leave `~/.claude.json` to Claude Code; it holds runtime state even if it caches a setting there.

Set `claude_code.installation_method` to `"direct_release"` to install the managed
Claude Code binary and launcher.
Chezmoi selects the configuration files separately through its ignore rules.

`claude_code.privacy.enabled` is a chezmoi init decision, set in `.chezmoi.toml.tmpl`. When true, `modify_settings.json` adds `claude_code.privacy_env` to `env`. When false, it removes those keys from the live file. An overlay init template can set it to false. Run `chezmoi init` after you change it.
