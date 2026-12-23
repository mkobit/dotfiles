# AI plugins, skills, and agents

Chezmoi manages the AI capabilities used by the supported tools.
The [`ai-content`](../python/ai_content/README.md) package builds one marketplace tree for each host and installs it through the host CLIs.
The [lifecycle design](../../docs/designs/ai-content-lifecycle.md) explains the rules and the migration.

## Add or change content

A declaration means on, and `hosts` says where. The [package README](../python/ai_content/README.md) lists all keys.
Put new content in `.chezmoidata/`. **To change an item that the base declares, use `[data.ai...]` in the overlay's `.chezmoi.toml.tmpl`, and then run `chezmoi init`.**
chezmoi merges data files in path order, so an overlay data file can lose to a base file without a message.

Authored content is trusted, so it is on in the base and in an overlay.
Each upstream source is off until the init template of the machine selects it. An overlay replaces that template, so it opts in to each source.
After that, a skill that a pin update adds to the `select` table of the source also turns on.

### Handwritten skill

Add `SKILL.md`. In an existing plugin, this is all that is necessary:

```text
dot_local/share/dotfiles-ai/exact_authored/exact_<marketplace>/exact_<plugin>/exact_skills/exact_<skill>/SKILL.md
```

A new marketplace also needs a declaration. The plugin declaration is optional:

```toml
[ai.marketplaces.team]
installation_method = "authored"
owner = "Example team"

[ai.authored_plugins.team.runbooks]
description = "Runbooks."
```

### Skill from an upstream repository

Review the source at the commit, and pin it:

```toml
[ai.plugins.example-skills]
kind = "skills"
repo = "owner/repo"
ref = "<40-character commit>"
sha256 = "<archive digest>"

[ai.plugins.example-skills.select]
daily = { plugin = "runbooks" } # goes into this authored plugin
weekly = {}                     # goes directly to the skill folder of each host
```

To get the digest, run `curl -fsSL https://codeload.github.com/<repo>/tar.gz/<ref> | sha256sum`.
Then select the source in the init template. Without this, chezmoi does not download it:

```toml
[data.ai.plugins.example-skills]
installation_method = "chezmoi_external"
```

### Plugin from a hosted marketplace

The host CLI downloads the marketplace with its own Git access, and there is no pin. Use this for a private marketplace:

```toml
[ai.marketplaces.internal-tools]
installation_method = "host_download"
source_locator = "<repository or URL>"
hosts = ["claude", "codex"]

[ai.marketplaces.internal-tools.plugins.deploy-helper]
```

The table name must be the name that the marketplace gives itself. Only Claude Code and Codex can use it.
If another tool registers the marketplace, use `installation_method = "preinstalled"` and no `source_locator`. Apply then installs the plugins of the table, and does not change the marketplace.
`chezmoi apply -R` updates it.

### Turn off a base item

```toml
[data.ai.authored_plugins.dotfiles.beads-workflows]
hosts = []

[data.ai.authored_plugins.dotfiles.code-writing.skills.java-writing]
hosts = []

[data.ai.plugins.openshell.select.debug-inference]
hosts = []

[data.ai.plugins.egm]
installation_method = "none" # also stops the download
```

For content of only some machines, put its declaration in an `if` in the init template.

### Download from a proxy or an internal store

```toml
# All GitHub sources
[data.ai.archive_hosts.github]
url_format = "https://proxy.example.com/github/{repo}/{ref}.tar.gz"

# One source. This has priority.
[data.ai.plugins.egm]
installation_method = "chezmoi_external"
url_format = "https://store.example.com/egm/{ref}.tar.gz"
```

The base `sha256` still applies, so a proxy must return the same bytes as GitHub.
If a store packs the archive again, also set `sha256` for that source, and update it with each pin.
chezmoi has no credential setting for these downloads, so the address must work without a login.

To use no network, keep the archive in the overlay. chezmoi does not deploy a source folder that starts with a dot:

```toml
[data.ai.plugins.obsidian]
installation_method = "chezmoi_external"
url_format = "file://{{ .chezmoi.sourceDir }}/.ai-archives/obsidian-{ref}.tar.gz"
```

All these forms install from the extracted copy on disk. The hosts do not contact the upstream marketplace.
For a hosted marketplace, set `source_locator` in `[data.ai.marketplaces.<name>]`.

## Authored capabilities

[Plugin source folders](../chezmoi/dot_local/share/dotfiles-ai/exact_authored/exact_dotfiles/) contain the skills and resources for each authored plugin.
A plugin that gets all its skills from upstream archives needs only a declaration, and no source folder.
The [authored catalog](../chezmoi/.chezmoidata/ai/authored_plugins/) stores descriptions, authors, and optional choices (`hosts`, `skills.<skill>.hosts`) under `ai.authored_plugins.<marketplace>.<plugin>`.
For Antigravity and Cursor, a plugin name can occur in only one marketplace.
An overlay can declare a marketplace with `installation_method = "authored"` in `ai.marketplaces.<name>` and put its plugins in [`exact_authored/`](../chezmoi/dot_local/share/dotfiles-ai/exact_authored/)`exact_<name>/`.
chezmoi deploys the sources to `~/.local/share/dotfiles-ai/authored/`, and the compiler writes `~/.local/share/dotfiles-ai/built/<host>/<marketplace>/` with generated manifests.

The desktop config selects Claude Code, Codex, Grok Build, and Antigravity by default.
[Cursor is now Grok Build](https://grok.com/news/cursor-is-now-grok-build).
The dotfiles still use the `cursor` host ID and the `~/.cursor/` directory.
The [OpenShell image config](../openshell/images/shared/sandbox-chezmoi.toml) selects Claude Code, Codex, and Antigravity.
Antigravity registration also requires an enabled `agy` installation method.
A plugin can replace the host list, and can have a native manifest for a host that needs extra fields.

## Third-party capabilities

The [marketplace catalog](../chezmoi/.chezmoidata/ai/marketplaces.toml) also declares marketplaces that a host downloads, and their plugins.
Apply removes a user-scope marketplace or plugin that no declaration names. To keep one that you added, declare its marketplace with `installation_method = "preinstalled"`.
The [plugin catalog](../chezmoi/.chezmoidata/ai/plugins/) pins complete upstream archives, which keep their hooks and agents. 
Each source has a pinned commit and archive SHA-256. Before you change a pin, review the upstream diff.

The [skill catalog](../chezmoi/.chezmoidata/ai/skills/) and the [agent catalog](../chezmoi/.chezmoidata/ai/agents.toml) select single skills and agents from pinned archives.
They are also `ai.plugins` tables, with a [`kind`](../python/ai_content/README.md#upstream-sources). Do not put them in the plugin catalog folder, because its pin checks need a `version` in each file.
The [init template](../chezmoi/.chezmoi.toml.tmpl) selects each source with `installation_method`, and the [archive external](../chezmoi/.chezmoiexternals/ai-archives.toml.tmpl) downloads, checks, and extracts it.
To remove a skill or an agent, delete its entry, or set `hosts = []` in an overlay. The next apply removes the copies that it owns.
Review upstream skills and agents at their pinned commit before adding them.

## Tool delivery

The [after-apply script](../chezmoi/.chezmoiscripts/run_after_ai-content.sh.tmpl) builds the trees and installs the plugins of each host.
Claude Code reads its tree in place. Codex, Antigravity, and Grok Build get copies.
Apply enables a plugin that you disabled, and replaces a declared Grok Build plugin, skill, or agent folder that you changed.
It keeps other folders in `~/.cursor/plugins/local`.
Selected upstream agents are delivered as native agents for Claude Code, native roles for Codex, or skills for Grok Build and Antigravity.

## Plan

```sh
mise run ai:plan
```

Run it in this repository. `ai:plan` shows what the next apply changes, and writes nothing. `chezmoi diff` does not show the generated content.
It uses the sources that chezmoi already deployed, so run `chezmoi apply --exclude scripts` first when they changed.

See [AI checks](TEST.md) for validation and tests.
