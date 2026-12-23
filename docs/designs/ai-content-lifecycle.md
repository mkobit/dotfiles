# AI content lifecycle

* **Status:** Implemented
* **Date:** 2026-12-22
* **Tracking:** Beads `dotfiles-6w9.8`

This document is the source of truth for how AI tool content is declared, built, installed, and removed.
Host behavior was checked on Linux with Claude Code 2.1.355, `codex-cli` 0.178.0, and `agy` 1.6.2.

## Problem

Upstream content takes three paths: whole plugins, single skills, and agents.
Each path has its own catalog shape and removal method.

* Removal uses ownership records, `retired` flags, `absent` states, a deselect stash, and `.chezmoiremove` entries.
* Templates hold the generation logic, so tests need chezmoi to check it.
* One Claude Code or Codex failure stops the run.
* An unused marketplace folder can stay on disk.

## Decisions

* One catalog declares all upstream content.
* One Python compiler builds all packages and marketplaces.
* Authored content has one source and one output tree for each host.
* An upstream marketplace is used from the pinned local copy. The compiler generates one only when the host cannot read any upstream marketplace.
* Upstream files stay unmodified.
* Apply converges. A failure or drift needs no recovery code, because the next apply repairs it.
* Hosts keep separate manifests while Codex [rejects Agent Plugins 1.1](https://github.com/openai/codex/issues/68670).

## Data model

The catalog is the current `ai.plugins` table in `.chezmoidata/ai/plugins/`.
It gains skill and agent sources.
Keeping the table keeps chezmoi overlay merge rules, pin automation, and installation choices.

```toml
[ai.plugins.example]
kind = "skills"                # plugins (default), skills, or agents
repo = "owner/repo"
ref = "<40-character commit>"
sha256 = "<archive digest>"
archive_host = "github"        # optional, selects ai.archive_hosts.<name>.url_format
skills_root = "skills"         # skills and agents only

[ai.plugins.example.select.some-skill]
plugin = "example"             # package that receives the skill
hosts = ["claude", "codex"]    # optional
```

`installation_method` stays the source-level opt-in, set in `.chezmoi.toml.tmpl`.
Selections are maps, because chezmoi merges maps but replaces lists.

### Switches

There are no boolean switches. `installation_method` says how content gets to the machine, and `hosts` says where it goes:

| Level | Switch |
|---|---|
| Pinned source, `ai.plugins.<name>` | `installation_method`. Without it, the source is off |
| Plugin, skill, or agent | `hosts`. A declaration means on, and `hosts = []` means off |
| Marketplace, `ai.marketplaces.<name>` | `installation_method`: `authored`, `host_download`, or `preinstalled`. For `preinstalled`, apply does not install, update, remove, or report it or its plugins |

To remove an item, set `hosts = []` or delete its declaration.
Removal is permanent: Claude Code also deletes the options, secrets, and data of the plugins.
To stop management of a marketplace but keep it, set `installation_method = "preinstalled"` and keep that declaration.

An overlay cannot delete a base key, so it needs a value that means off. `hosts` already had one, and a second key could contradict it.
Plugins and skills have no `installation_method`, because they come with their marketplace or archive.
The method of a marketplace is not inferred from `source_locator`, because an overlay cannot delete an inherited key, and an empty table must be an error.

### Download addresses

`url_format` on a source, or else on its `ai.archive_hosts` table, gives the download address, as for the binaries.
An overlay can use it for a proxy or an internal store. The address is not part of the trust: `sha256` checks the bytes.

### Undeclared marketplaces and plugins

Apply removes a user-scope marketplace or plugin that is not declared, also one that you added by hand.
It keeps these:

* Built-in marketplaces and their plugins, such as `claude-plugins-official` and `openai-curated`. The base catalog declares them as `preinstalled`.
* Marketplaces and plugins that a work wrapper loads before a tool runs. The overlay declares each one as `preinstalled`, because one from an earlier run can be present during apply.
* Project-scope installs, and plugins that do not come from a marketplace.

A Claude Code plugin that a declared plugin needs as a dependency must also be declared.

An empty catalog, a content error, or a host list that apply cannot read removes nothing.

| Declared | Derived by the compiler |
|---|---|
| Source, pin, selection, hosts, installation choice | Marketplace source, manifests, versions, package paths, digests |

The compiler and the installer take JSON and paths and do not depend on chezmoi.
This keeps them usable if another tool replaces chezmoi.

Hosted internal marketplaces are fully trusted and stay live registrations.
The host downloads from them, so they have no pin.

Marketplaces that a host downloads are in `ai.marketplaces`, with their plugin choices under `ai.marketplaces.<name>.plugins`.
The installer registers them, installs and enables their plugins, and updates them on `chezmoi apply -R`.

## Build

1. chezmoi externals download each pinned archive, check its digest, and extract it to `sources/<name>/`. An exact folder removes stray files and sources that are not selected.
2. One `run_after` script passes the merged catalog to the package as JSON.
3. The compiler builds all trees in memory. The first content error stops the run before a change.
4. The installer replaces each `<host>/<marketplace>/` tree that changed, and then converges the hosts.

The same inputs give the same bytes: sorted output, normalized modes, and no timestamps.
The version of a generated package is `1.0.0+<digest of its content>`.

Claude Code [runs local marketplace plugins in place](https://code.claude.com/docs/en/plugins/loading.md).
A new tree is live for Claude at the next session or plugin reload, and changed hook scripts are live immediately.
Codex and Antigravity run a copy.

The compiler rejects special files and links that leave the package.

### Upstream marketplaces

The compiler uses an upstream marketplace only when each selected entry has a relative source inside the archive.
An entry with a Git, npm, or URL source would fetch live content, so the compiler rejects it.

The `egm`, `chezmoi`, and `obsidian` upstream marketplaces keep the current plugin IDs.
Codex reads the Claude marketplace of `chezmoi-skills`, so that source needs no generated Codex marketplace.

### Package

The compiler is a `uv` workspace member with a library and a command-line entry point.
It has no runtime dependencies, because apply runs it before `uv` and Mise can be present.
It keeps the current Python 3.8 floor and compatibility test.

## Trust

The `ref` and `sha256` of each source in the catalog are the trust boundary.
chezmoi stops apply when an archive has a different digest.

A pin change can add hooks, scripts, MCP servers, or agents.
Review the upstream diff in the pin pull request before you merge it.
A committed inventory of each source did not add integrity to a fixed pin, and it needed a manual step for each update, so the build has none.

Host protection is not equal.
Codex [asks you to trust a changed hook](https://learn.chatgpt.com/docs/hooks).
Antigravity [runs bundled hooks](https://antigravity.google/docs/plugins?tab=cli) while the plugin is enabled.

Archives with a checked SHA-256 do not use the Git checkout path that [Plugin4Shell](https://labs.cloudsecurityalliance.org/research/csa-research-note-plugin4shell-ai-coding-agent-supply-chain/) attacked.

## Install and converge

One state file maps each item that a host does not show to a digest, a marketplace address, or the host that owns a folder.

| Case | Behavior |
|---|---|
| Declared, absent or disabled | Install and enable |
| Content differs | Update |
| Installed by apply, not declared or not for this host | Remove |
| Undeclared marketplace or plugin of Claude Code or Codex | Remove, also one that a person added |
| `preinstalled` | No change to the marketplace and its plugins |
| Declared folder with the name of a folder that apply did not make | Replace |
| Other folder or Antigravity plugin that apply did not install | Keep |
| Host CLI missing | Keep its records and trees for a later run |
| Host command fails | Stop work on that host, continue with the others, exit with an error. The next apply converges |
| Rollback | Revert the pin in Git and apply |

A second apply with the same inputs makes no host changes.
A failed chezmoi download stops apply before the compiler runs.

### Host rules

| Host | Plugins | Move a marketplace path | Find a change |
|---|---|---|---|
| Claude Code | Register the built marketplace, install through the CLI | `add` only. **Never remove first**: removal deletes plugin options, secrets, and data. `add` cannot move to a remote source, so apply reports an error | Not necessary, it runs in place |
| Codex | Same. `plugin add` also enables a plugin and replaces its copy | `remove`, then `add` | Digest in the state |
| Antigravity | Install the built folder with `agy`, then enable it. An installation over the copy keeps a disabled plugin disabled | Not applicable | Digest in the state |
| Cursor and Grok Build | Folder copy | Not applicable | Compare the folder |

Apply does not find an edit in the copy of Codex or Antigravity.
Apply deletes a built tree only after the commands of its host succeed, because a Codex marketplace without its folder makes each Codex list command fail.

Agents and direct skills are owned file copies on every host.
Antigravity delivery stays off when `agy` is not selected for installation.

Keep these protections: symlink refusal in state and target paths, and the Codex name and description limits.

`plan` shows what the next apply changes, because `chezmoi diff` no longer shows generated files.

## Migration on each machine

1. Merge and run `chezmoi init`. The old rendered configuration does not have the new keys.
2. Run `chezmoi apply --exclude scripts`, then `mise run ai:plan`, and check each removal.
3. Run `chezmoi apply`.

Apply converts the first state format, so it can remove an item that is deselected in the same update.
It deletes the trees and state files of the earlier plugin bridge after Claude Code and Codex finish without an error.
It does not read the records of that bridge. An Antigravity or Cursor plugin that the same update deselects stays, and a person must delete it.

The `chezmoi init` template reads the current Obsidian answer as its default, so a non-interactive run does not remove Obsidian.

Apply fails with the old and new key names when it finds an old key.
It does not ignore old keys, because that would remove installed content.

## Tests

Tests run the compiler with fixture folders and no chezmoi or host CLI. Integration tests check the externals with fixture archives.
Installer tests use fake host commands and a temporary HOME.
A test fixture fails the run if HOME or a host configuration folder is the real one.

## Overlay changes

This section is for an overlay that has the keys from before `ai_content`. The [recipes](../../src/ai/README.md#add-or-change-content) show the final form.

An overlay replaces `.chezmoi.toml.tmpl` and can add files to the source tree.
Declare new items in `.chezmoidata/`, and change base items in the init template, because a data file can lose to a base file with a later path.

The overlay build merges this repository and private repositories into one chezmoi source root, with a method like `rsync`.
That merge must:

* Copy the new compiler package in `src/python/`.
* Delete files that the base repository removed. A stale data file or template keeps old keys in the merged tree.

The overlay generates its own internal marketplaces.
Each becomes an authored marketplace with the same per-host output.
It also uses two hosted internal marketplaces, which move to `ai.marketplaces`.

### Catalog and configuration keys

| Today | Overlay action |
|---|---|
| `ai.plugins.<name>` with `repo`, `ref`, `sha256`, `installation_method` | No change. Delete `path`. Rename `host` to `archive_host`, and `url` to `url_format` |
| `ai.skills.external.<name>` | Move to `ai.plugins.<name>` with `kind = "skills"`. Change `"present"` to `select.<skill> = {}`, `"absent"` to no entry or `hosts = []`, and a host name to `hosts`. Move `plugin` into each selection. Add `installation_method` to the init template. `repo` and a 40-character `ref` are necessary. Declare each `plugin` in `ai.authored_plugins` |
| `skill_file`, `skills_root` | Keep on the moved source |
| Per-source `url` and `host` | Rename to `url_format`, which can use `{repo}` and `{ref}`, and to `archive_host` |
| `ai.agents.external.<name>` with `agents_root` | Move to `ai.plugins.<name>` with `kind = "agents"`, and `agents.<path>` to `select.<path>`. Add `installation_method` to the init template. Agents now follow `ai.default_hosts`. To deliver them to a host that is not in it, set `hosts` on the source |
| `ai.skills.hosts.<host>.url_format`, `github_archives.tar_gz_url_format` | Move to `ai.archive_hosts.<host>.url_format` |
| `ai.plugin_bridge.marketplaces` and `capabilities` for upstream plugins | Delete |
| `ai.plugin_bridge.marketplaces`, `plugins`, `capabilities` for public, internal, or host-provided marketplaces | Move to `ai.marketplaces`, with each plugin in `ai.marketplaces.<name>.plugins.<plugin>`. Add `installation_method = "host_download"`. Delete `source`, `marketplace`, `source_type`, and `order`. Replace the keys of a host-provided marketplace with `installation_method = "preinstalled"` |
| `ai.plugin_bridge.marketplaces.<name>` with `authored = true` | Move to `ai.marketplaces.<name>` with `installation_method = "authored"`. Delete `authored`, `source_type`, `source_locator`, `source`, and `trust_class` |
| `capabilities.<authored plugin>`: `hosts`, `skills.<name>` | Move to `ai.authored_plugins.<marketplace>.<plugin>`. Change `skills.<name> = "absent"` to `skills.<name>.hosts = []` |
| `enabled` | Delete `true`. Change `false` to `hosts = []` |
| `environments` | Delete. In the init template, put the declaration in an `if`. For an authored plugin, put `hosts = []` in the `if`, because its folder turns it on |
| `host_paths`, `package_path` | Delete. The compiler sets paths |
| `ai.plugin_bridge.default_hosts` | Move to `ai.default_hosts` |
| `ai.plugin_bridge.environment` | Delete. An own template can read its own key instead |
| `ai.plugin_bridge.marketplace` (old single form) | Delete |
| `ai.plugins.<plugin>` identity for authored plugins | Move to `ai.authored_plugins.<marketplace>.<plugin>`. Replace `host_dirs` with a `<host>/skills/` folder or native manifests |
| `ai.plugin_manifest_paths` | Delete |
| `retired` flags | Delete. Apply removes an owned item that has no declaration |

### Source tree

| Today | Overlay action |
|---|---|
| `dot_local/share/agent-plugins/<root>/exact_plugins/` | Move to `dot_local/share/dotfiles-ai/exact_authored/exact_<marketplace>/`. Delete the marketplace index files and the remaining files of the old folder |
| Native `plugin.json` or `plugin.json.tmpl` overrides | Keep them with the moved plugin |
| Own `.chezmoiignore.tmpl` that includes `ai/plugin-ignore` | Remove the include. An empty template stays for one release. Keep `!.local/share/dotfiles-ai/sources/**` and the other base patterns, because the patterns also apply to the extracted sources |
| Folder with only `.gitkeep`, for a plugin of upstream skills | Delete. The declaration is sufficient |
| Own externals or scripts that call `src/python/skill_filter` or `python/filter-interpreter` | Remove them. Both are deleted. The interpreter template is now `python/interpreter` |
| Own `.chezmoiremove` entries for AI content | Delete after each machine applies once |
| Merge of `src/python/` | Must include the compiler package |

The OpenShell configuration in this repository, `src/openshell/images/shared/sandbox-chezmoi.toml`, needs the same changes.

## Delivery

Each step is one pull request with its own Beads issue.

1. Compiler library for upstream plugins, with no apply changes.
2. Inventory, lock, and CI check. Removed later, see [Trust](#trust).
3. Authored outputs for each host. Update the metadata and content checks that use the authored paths.
4. State file, installer, machine migration, and `plan`. Apply switches to the new path.
5. Skills and agents move to `ai.plugins`. Update the pin tools for sources without a `version`. Remove the old externals and templates.
6. Check the overlay table against a synthetic overlay.
7. Reduce the package to generate and converge (`dotfiles-y3z`).
8. Replace the boolean switches with `installation_method` and `hosts` (`dotfiles-b6h`).

Steps 1 and 4 replace `dotfiles-6w9.6`.
Update the [AI deployment rules](../../src/ai/AGENTS.md), which assign generation to templates, in the step that changes each path.

## Alternatives

* **One catalog in chezmoi templates:** a smaller change, but the three paths stay and generation stays hard to test.
* **Hosts fetch upstream marketplaces:** less code, but there is no single pinned local copy.
* **Rulesync:** not adopted. It has no templating, lost restrictions without warnings, and its releases were not reproducible.
* **Agent Plugins 1.1 as the only format:** wait for Codex support.

## Open questions

* Which marketplace names does the work wrapper load? The overlay declares them.
* Which OS and `/usr/bin/python3` version does the work machine have?

Not checked: macOS, and Cursor and Grok Build behavior.
