# AI plugins, skills, and agents

Chezmoi manages the AI capabilities used by the supported tools.
The [`ai-content`](../python/ai_content/README.md) package builds one marketplace tree for each host and installs it through the host CLIs.
The [lifecycle design](../../docs/designs/ai-content-lifecycle.md) explains the rules and the migration.

## Authored capabilities

[Plugin source folders](../chezmoi/dot_local/share/dotfiles-ai/exact_authored/exact_dotfiles/) contain the skills and resources for each authored plugin.
A plugin that gets all its skills from upstream archives uses a tracked `.gitkeep` to preserve its source folder.
The [authored catalog](../chezmoi/.chezmoidata/ai/authored_plugins/) stores descriptions, authors, and optional choices (`enabled`, `hosts`, `environments`, `host_dirs`, `skills.<skill>`) under `ai.authored_plugins.<marketplace>.<plugin>`.
Each plugin name can occur in only one authored marketplace.
An overlay can declare a marketplace with `authored = true` in `ai.marketplaces.<name>` and put its plugins in [`exact_authored/`](../chezmoi/dot_local/share/dotfiles-ai/exact_authored/)`exact_<name>/`.
chezmoi deploys the sources to `~/.local/share/dotfiles-ai/authored/`, and the compiler writes `~/.local/share/dotfiles-ai/built/<host>/<marketplace>/` with generated manifests.

The desktop config selects Claude Code, Codex, Grok Build, and Antigravity by default.
[Cursor is now Grok Build](https://grok.com/news/cursor-is-now-grok-build).
The dotfiles still use the `cursor` host ID and the `~/.cursor/` directory.
The [OpenShell image config](../openshell/images/shared/sandbox-chezmoi.toml) selects Claude Code, Codex, and Antigravity.
Antigravity registration also requires an enabled `agy` installation method.
A plugin can replace the host list, and can have a native manifest for a host that needs extra fields.

## Third-party capabilities

The [marketplace catalog](../chezmoi/.chezmoidata/ai/marketplaces.toml) also declares public, internal, and host-provided marketplaces and their plugins.
Apply removes a user-scope marketplace or plugin that no declaration names. To keep one that you added, declare its marketplace with `policy = "ignore"`.
The [plugin catalog](../chezmoi/.chezmoidata/ai/plugins/) pins complete upstream archives, which keep their hooks and agents. The [archive external](../chezmoi/.chezmoiexternals/ai-archives.toml.tmpl) downloads them.
Each archive has a committed [lock](../python/ai_content/README.md#locks), and CI checks it. After you change a pin, run `mise run ai:lock` and review the diff.

The [skill catalog](../chezmoi/.chezmoidata/ai/skills/) selects individual upstream skills from archives pinned by commit and checksum.
Each source declares a target `plugin` (required when selecting non-Antigravity skills).
A portable skill goes to `skills/` of the plugin source folder, so a host with its own `host_dirs` folder does not get it.
Set a deselected skill to `"absent"` first so the host removal templates prune old direct copies. Delete the entry after machines have had time to apply; later machines need manual cleanup.
A host-specific skill goes only to the package of that host, except Antigravity-specific skills, which use its direct skill directory.
The [agent catalog](../chezmoi/.chezmoidata/ai/agents.toml) selects upstream agents separately.
Review upstream skills and agents at their pinned commit before adding them.

## Tool delivery

The [after-apply script](../chezmoi/.chezmoiscripts/run_after_ai-content.sh.tmpl) builds the trees and installs the plugins of each host.
Claude Code reads its tree in place. Codex, Antigravity, and Grok Build get copies, which apply compares by content.
Apply keeps a plugin that you disabled disabled, and replaces a managed copy that you changed.
It reports other folders in `~/.cursor/plugins/local` and keeps them.
Selected upstream agents are delivered as native agents for Claude Code, native roles for Codex, or skills for Grok Build and Antigravity.
The [agent external](../chezmoi/.chezmoiexternals/ai-agents.toml.tmpl) defines these transformations.

## Plan and verify

```sh
mise run ai:plan    # show what the next apply changes, without a change
mise run ai:verify  # compare the installed content with the records of the last apply
```

`chezmoi diff` does not show the generated content. `ai:plan` uses the sources and archives that chezmoi already deployed, so run `chezmoi apply --exclude scripts` first when they changed.
Both commands exit with status 1 when they find a problem.
The records are in `~/.local/state/dotfiles/ai-content.json`.

See [AI checks](TEST.md) for validation and tests.
