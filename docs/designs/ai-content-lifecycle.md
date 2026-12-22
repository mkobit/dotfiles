# AI content lifecycle

* **Status:** Implemented
* **Date:** 2026-12-22
* **Tracking:** Beads `dotfiles-6w9.8`

This document is the source of truth for how AI tool content is declared, built, installed, verified, and removed.
Host behavior was checked on Linux with Claude Code 2.1.355, `codex-cli` 0.178.0, and `agy` 1.6.2.

## Problem

Upstream content takes three paths: whole plugins, single skills, and agents.
Each path has its own catalog shape and removal method.

* Removal uses ownership records, `retired` flags, `absent` states, a deselect stash, and `.chezmoiremove` entries.
* Templates hold the generation logic, so tests need chezmoi to check it.
* Apply enables a plugin again after you disable it.
* One Claude Code or Codex failure stops the run.
* An unused marketplace folder can stay on disk.
* A pin update can add hooks or MCP servers without a separate review.

## Decisions

* One catalog declares all upstream content.
* One Python compiler builds all packages and marketplaces.
* Authored content has one source and one output tree for each host.
* An upstream marketplace is used from the pinned local copy. The compiler generates one only when the host cannot read any upstream marketplace.
* Upstream files stay unmodified.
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
host = "github"                # archive URL format
skills_root = "skills"         # skills and agents only

[ai.plugins.example.select.some-skill]
enabled = true
plugin = "example"             # package that receives the skill
hosts = ["claude", "codex"]    # optional
```

`installation_method` stays the source-level opt-in, set in `.chezmoi.toml.tmpl`.
Selections are maps with `enabled` flags, never lists.

### Policy

Each marketplace and plugin has one `policy`, which an overlay can override.

| `policy` | Behavior |
|---|---|
| `install` (default) | Converge to the declared content |
| `remove` | Remove it and its plugins |
| `ignore` | Do not install, update, remove, or report it |

An owned item that is no longer declared gets `remove`.
To stop management but keep an item, set `ignore` and keep that declaration. Apply removes an item that has no declaration.
Removal is permanent: Claude Code also deletes the options, secrets, and data of the plugins.

An authored or internal marketplace uses the same policy as an upstream one.

### Undeclared marketplaces and plugins

Apply removes a user-scope marketplace or plugin that is not declared, also one that you added by hand.
It keeps these:

* Built-in marketplaces and their plugins, such as `claude-plugins-official` and `openai-curated`. The base catalog declares them with `ignore`.
* Marketplaces and plugins that a work wrapper loads before a tool runs. The overlay declares each one with `ignore`, because one from an earlier run can be present during apply.
* Project-scope installs, and plugins that do not come from a marketplace.
* Plugins that a declared Claude Code plugin needs as a dependency. Claude Code lists them as normal user installs.
* Undeclared plugins of a `host-provided` marketplace, unless this repository installed them.

Apply removes nothing on a host when the catalog is empty or the host list cannot be read.
When a source does not build, apply installs the others and removes nothing, because an undeclared item can come from the failed source, also under a new name.

| Declared | Derived by the compiler |
|---|---|
| Source, pin, selection, hosts, installation choice | Marketplace source, manifests, versions, package paths, digests |

The compiler and the installer take JSON and paths and do not depend on chezmoi.
This keeps them usable if another tool replaces chezmoi.

Hosted internal marketplaces are fully trusted and stay live registrations.
The host downloads from them, so they have no pin and no lock.

Marketplaces that the compiler does not build (`public`, `internal`, `host-provided`) move to `ai.marketplaces`, with their plugin choices under `ai.marketplaces.<name>.plugins`.
The installer registers them, installs and enables their plugins, and updates owned ones on `chezmoi apply -R`, as today.

## Build

1. chezmoi downloads each pinned archive as one file and deploys the authored sources to an input folder.
2. One `run_after` script passes the merged catalog to the compiler as JSON.
3. The compiler checks each digest, extracts, and writes `<host>/<marketplace>/` trees in a staging folder.
4. It replaces a tree only when the content changed, with two renames and rollback.
5. The same script then runs the installer.

The same inputs give the same bytes: sorted output, normalized modes, and no timestamps.
The version of a generated package is `1.0.0+<digest of its content>`.

Claude Code [runs local marketplace plugins in place](https://code.claude.com/docs/en/plugins/loading.md).
A new tree is live for Claude at the next session or plugin reload, and changed hook scripts are live immediately.
Codex and Antigravity run a copy.

The Python 3.8 floor has no dependable `tarfile` filters, so the compiler rejects absolute paths, `..`, special files, and links that leave the package.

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

A committed lock holds, for each source, the archive SHA-256 and every item in the content that the source can deliver that can run code or grant access:

* Hooks and hook modules, as files, in manifests, or in marketplace entries
* MCP servers and bundles, language servers, monitors, sidecars, and apps
* `bin/` files, scripts, workflows, and files with an execute bit
* Agents, rules, commands, output styles, and tool grants or shell commands in skill files
* Plugin dependencies, header helpers, channels, and user settings

An unknown manifest key fails the build, so a new host feature cannot pass without a review.

Each source has one lock file in `src/chezmoi/.ai-lock/<source>.json`.
chezmoi does not deploy or merge this folder, so an overlay file replaces a base file with the same name.

Every pin change needs a new lock.
The build stops for a source when its archive or inventory does not match the lock, and keeps the last good package.
CI runs the same check.
You approve a change when you update the lock and review its diff.

The pin bot cannot write the lock, so each AI pin pull request waits for a person.
This is intentional, and it applies to [Renovate auto-merge](renovate-auto-merge.md).

Host protection is not equal.
Codex [asks you to trust a changed hook](https://learn.chatgpt.com/docs/hooks).
Antigravity [runs bundled hooks](https://antigravity.google/docs/plugins?tab=cli) while the plugin is enabled.

Archives with a checked SHA-256 do not use the Git checkout path that [Plugin4Shell](https://labs.cloudsecurityalliance.org/research/csa-research-note-plugin4shell-ai-coding-agent-supply-chain/) attacked.

## Install and converge

One state file records each delivered item: host, kind, identity, pins, digests, and ownership.
It replaces the ownership file and the receipts.

| Case | Behavior |
|---|---|
| Declared, absent | Install and record |
| Owned, content differs | Update |
| Owned, not declared, or `policy = "remove"` | Remove |
| `policy = "ignore"` | No change and no report. An ignored plugin stays in its built marketplace, which Claude Code reads in place |
| Renamed | Remove the old identity and install the new one in one run |
| Undeclared marketplace or plugin, not owned | Remove |
| Other file that is not owned | Report, do not change |
| Owned, disabled by you | Keep disabled and report |
| Owned, edited by you | Replace with the declared content and report |
| Host CLI missing | Keep the records for a later run |
| One item fails | Keep its last good state, continue, exit with an error |
| Rollback | Revert the pin and lock in Git and apply |

The installer writes state after each change.
A second apply with the same inputs makes no host changes.

A failed chezmoi download stops apply before the compiler runs.
A new machine has no last good package.

### Host rules

| Host | Plugins | Move a marketplace path | Update a disabled plugin |
|---|---|---|---|
| Claude Code | Register the built marketplace, install through the CLI | `add` only. **Never remove first**: removal deletes plugin options, secrets, and data. `add` cannot move to a remote source, so apply reports an error | No action, it runs in place |
| Codex | Same | `remove`, then `add`. This keeps the disabled state | Wait until enabled, because `plugin add` enables it |
| Antigravity | Install the built folder with `agy` | Not applicable | Install over the copy, do not uninstall first |
| Cursor and Grok Build | Owned folder copy | Not applicable | Not applicable |

Agents and direct skills are owned file copies on every host.
Antigravity delivery stays off when `agy` is not selected for installation.

Keep these current protections: symlink refusal in state and target paths, the Cursor copy lock, the Codex broken marketplace repair, and the Codex name and description limits.

### Verify

`verify` reads files only and ignores host files and `__pycache__`.
For Claude Code, it checks that the registered marketplace path is the built tree and that the tree matches its digest.
For other hosts, it compares the installed copy with the built tree.

`plan` shows what the next apply changes, because `chezmoi diff` no longer shows generated files.

## Migration on each machine

1. Merge and run `chezmoi init`. The old rendered configuration does not have the new keys.
2. Run `chezmoi apply --exclude scripts`, then `mise run ai:plan`, and check each removal.
3. Run `chezmoi apply`.

The first installer run takes the ownership file and the Cursor markers of the earlier bridge as its records.
These records have no source, and it ignores lines that do not prove ownership.
It registers each new path before it deletes the old trees and state files, and deletes them only when no host uses them and there was no error.
An unmarked Cursor copy from before the markers is only reported.
Step 5 of the delivery also takes over agents and direct skills. It adopts a file only when its digest matches.

The `chezmoi init` template reads the current Obsidian answer as its default, so a non-interactive run does not remove Obsidian.

Apply fails with the old and new key names when it finds an old key.
It does not ignore old keys, because that would remove installed content.

## Tests

Tests run the compiler with fixture archives and no chezmoi or host CLI.
Installer tests use fake host commands and a temporary HOME.
A test fixture fails the run if HOME or a host configuration folder is the real one.

## Overlay changes

An overlay replaces `.chezmoi.toml.tmpl` and can add files to the source tree.

The overlay build merges this repository and private repositories into one chezmoi source root, with a method like `rsync`.
That merge must:

* Copy the new compiler package in `src/python/`.
* Copy the hidden `.ai-lock/` folder.
* Delete files that the base repository removed. A stale data file or template keeps old keys in the merged tree.

The overlay generates its own internal marketplaces.
Each becomes an authored marketplace with the same per-host output.
It also uses two hosted internal marketplaces, which move to `ai.marketplaces`.

### Catalog and configuration keys

| Today | Overlay action |
|---|---|
| `ai.plugins.<name>` with `repo`, `ref`, `sha256`, `installation_method` | No change. Delete `path` |
| `ai.skills.external.<name>` | Move to `ai.plugins.<name>` with `kind = "skills"`. Change `"present"`, `"absent"`, or a host name to `select.<skill>.enabled` and `hosts`. Move `plugin` into each selection. Add `installation_method` to the init template. `repo` and a 40-character `ref` are necessary. Declare each `plugin` in `ai.authored_plugins` |
| `skill_file`, `skills_root`, per-source `url` | Keep on the moved source |
| `ai.agents.external.<name>` with `agents_root` | Move to `ai.plugins.<name>` with `kind = "agents"`, and `agents.<path>` to `select.<path>`. Add `installation_method` to the init template. Agents now follow `ai.default_hosts`. To deliver them to a host that is not in it, set `hosts` on the source |
| `ai.skills.hosts.<host>.url_format`, `github_archives.tar_gz_url_format` | Move to `ai.archive_hosts.<host>.url_format` |
| `ai.plugin_bridge.marketplaces` and `capabilities` for upstream plugins | Delete |
| `ai.plugin_bridge.marketplaces`, `plugins`, `capabilities` for public, internal, or host-provided marketplaces | Move to `ai.marketplaces`, with each plugin in `ai.marketplaces.<name>.plugins.<plugin>`. `order` stays. Delete `source` and `marketplace` |
| `ai.plugin_bridge.marketplaces.<name>` with `authored = true` | Move to `ai.marketplaces.<name>`. Delete `source_type`, `source_locator`, `source`, and `trust_class` |
| `capabilities.<authored plugin>`: `enabled`, `hosts`, `environments`, `skills.<name>` | Move to `ai.authored_plugins.<marketplace>.<plugin>` |
| `host_paths`, `package_path` | Delete. The compiler sets paths |
| `ai.plugin_bridge.default_hosts`, `environment` | Move to `ai.default_hosts`, `ai.environment` |
| `ai.plugin_bridge.marketplace` (old single form) | Delete |
| `ai.plugins.<plugin>` identity and `host_dirs` for authored plugins | Move to `ai.authored_plugins.<marketplace>.<plugin>` |
| `ai.plugin_manifest_paths` | Delete |
| `retired` flags | Delete. Apply removes an owned item that has no declaration |

### Source tree

| Today | Overlay action |
|---|---|
| `dot_local/share/agent-plugins/<root>/exact_plugins/` | Move to `dot_local/share/dotfiles-ai/exact_authored/exact_<marketplace>/`. Delete the marketplace index files and the remaining files of the old folder |
| Native `plugin.json` or `plugin.json.tmpl` overrides | Keep them with the moved plugin |
| Own `.chezmoiignore.tmpl` that includes `ai/plugin-ignore` | Remove the include. An empty template stays for one release |
| Folder with only `.gitkeep`, for a plugin of upstream skills | Delete. The declaration is sufficient |
| Own externals or scripts that call `src/python/skill_filter` or `python/filter-interpreter` | Remove them. Both are deleted. The interpreter template is now `python/interpreter` |
| Own `.chezmoiremove` entries for AI content | Delete after each machine applies once |
| No lock | Run `python scripts/ai_locks.py lock --source <merged source root>`, and commit `.ai-lock/<source>.json` for each overlay source. The script downloads without a login, so for a private archive use `python -m ai_content lock` with a local copy |
| Merge of `src/python/` | Must include the compiler package |

A machine that did not apply for a long time can have ownership records in an older format.
Before the migration, apply the last overlay version without these changes once. This records the owner of each overlay plugin.

The OpenShell configuration in this repository, `src/openshell/images/shared/sandbox-chezmoi.toml`, needs the same changes.

## Delivery

Each step is one pull request with its own Beads issue.

1. Compiler library for upstream plugins, with no apply changes.
2. Inventory, lock, and CI check.
3. Authored outputs for each host. Update the metadata and content checks that use the authored paths.
4. State file, installer, machine migration, `verify`, and `plan`. Apply switches to the new path.
5. Skills and agents move to `ai.plugins`. Update the pin tools for sources without a `version`. Remove the old externals and templates.
6. Check the overlay table against a synthetic overlay.

Steps 1 and 4 replace `dotfiles-6w9.6`.
Update the [AI deployment rules](../../src/ai/AGENTS.md), which assign generation to templates, in the step that changes each path.

## Alternatives

* **One catalog in chezmoi templates:** a smaller change, but the three paths stay and generation stays hard to test.
* **Hosts fetch upstream marketplaces:** less code, but there is no single pinned local copy.
* **Rulesync:** not adopted. It has no templating, lost restrictions without warnings, and its releases were not reproducible.
* **Agent Plugins 1.1 as the only format:** wait for Codex support.

## Open questions

* Keep a plugin disabled after you disable it? The implementation does this.
* Which marketplace names does the work wrapper load? The overlay declares them.
* Which OS and `/usr/bin/python3` version does the work machine have?

Not checked: macOS, and Cursor and Grok Build behavior.
