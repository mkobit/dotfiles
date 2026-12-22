# AI plugins, skills, and agents

Chezmoi manages the AI capabilities used by the supported tools.
The repository generates local plugins and marketplaces, selects third-party capabilities, and registers them with each tool.

## Authored capabilities

[Plugin source folders](../chezmoi/dot_local/share/agent-plugins/marketplace/exact_plugins/) contain the shared skills and resources for each authored plugin.
A plugin that gets all its skills from upstream archives uses a tracked `.gitkeep` to preserve its source folder.
The [authored catalog](../chezmoi/.chezmoidata/ai/authored_plugins/) stores descriptions and authors under `ai.authored_plugins.<marketplace>.<plugin>`.
Each plugin name can occur in only one authored marketplace.
An overlay can declare a generated marketplace with `authored = true` and its own `source_locator`.
Put each package under `exact_plugins/` in that marketplace's source folder.
The `dotfiles` marketplace also accepts identity data from `ai.plugins.<plugin>` for older overlays.
The [authored plugin template](../chezmoi/.chezmoitemplates/ai/authored-plugins) resolves the hosts, package directories, and selected skills.
The [manifest external](../chezmoi/.chezmoiexternals/ai-plugin-manifests.toml.tmpl) writes the marketplace indexes and plugin manifests from local data during `chezmoi apply`.
The marketplace and client installers use the same package paths.

The desktop config selects Claude Code, Codex, Grok Build, and Antigravity by default.
[Cursor is now Grok Build](https://grok.com/news/cursor-is-now-grok-build).
The dotfiles still use the `cursor` host ID and the `~/.cursor/` directory.
The [OpenShell image config](../openshell/images/shared/sandbox-chezmoi.toml) selects Claude Code, Codex, and Antigravity.
Antigravity registration also requires an enabled `agy` installation method.
Overlays can replace the host list per plugin and supply a native manifest for a host that needs extra fields.

## Third-party capabilities

The [marketplace catalog](../chezmoi/.chezmoidata/ai/plugin-bridge.toml) supports generated, public, internal, and host-provided marketplaces and their plugins.
Host-provided marketplaces remain under the host's control.
Complete upstream plugin archives are pinned and retain their upstream files, including hooks and agents.
Each archive has a committed [lock](../python/ai_content/README.md#locks), and CI checks it. After you change a pin, run `mise run ai:lock` and review the diff.
See the [plugin external](../chezmoi/.chezmoiexternals/ai-upstream-plugins.toml.tmpl) and [plugin catalog](../chezmoi/.chezmoidata/ai/plugins/).

The [skill catalog](../chezmoi/.chezmoidata/ai/skills/) selects individual upstream skills from archives pinned by commit and checksum.
Each source declares a target `plugin` (required when selecting non-Antigravity skills).
Portable skills enter each selected package for that plugin.
Set a deselected skill to `"absent"` first so the host removal templates prune old direct copies. Delete the entry after machines have had time to apply; later machines need manual cleanup.
Host-specific skills follow the selected host package, except Antigravity-specific skills, which use its direct skill directory.
The [agent catalog](../chezmoi/.chezmoidata/ai/agents.toml) selects upstream agents separately.
Review upstream skills and agents at their pinned commit before adding them.

## Tool delivery

The [plugin bridge](../python/skill_filter/skill_filter/plugin_bridge.py) registers marketplaces and plugins through the Claude Code and Codex CLIs.
For generated plugins, the bridge compares each installed copy with its package and reinstalls a copy that differs, even when the version is the same.
The Antigravity check uses the same comparison.
Grok Build receives the selected authored packages as local copies.
The installer updates and removes copies it owns and adopts matching copies from earlier versions.
It reports each other unmarked directory in `~/.cursor/plugins/local` and keeps it, except unchanged copies listed in `RETIRED` in [`cursor_local.py`](../python/skill_filter/skill_filter/cursor_local.py), which it removes.
Antigravity uses `agy` to install plugin directories and can also receive selected skills directly.
Selected upstream agents are delivered as native agents for Claude Code, native roles for Codex, or skills for Grok Build and Antigravity.
The [agent external](../chezmoi/.chezmoiexternals/ai-agents.toml.tmpl) defines these transformations.

## Installation receipts

After a successful reconcile, the plugin bridge writes `~/.local/state/dotfiles/agent-plugin-receipts.json`.
It holds one receipt for each owned plugin and host: marketplace, version, upstream pins, package digest, and installed digest.
The receipts have no timestamps.

Run this command to compare each receipt with its package and installed copy:

```sh
python3 -S -B "$(chezmoi source-path)/../python/skill_filter/skill_filter/plugin_bridge.py" verify
```

The command reads files only.
It does not run a host CLI, so it does not check that a plugin is enabled.
It exits with status 1 when it finds drift or finds no state.
Plugins from public, internal, and host-provided marketplaces have no local package, so the command reports them as unverified.
The receipts do not include Grok Build copies.

See [AI checks](TEST.md) for validation and tests.
