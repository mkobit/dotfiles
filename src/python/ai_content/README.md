# ai-content

Builds AI tool content from extracted archives and authored sources, and makes each host hold it.
See the [AI content lifecycle design](../../../docs/designs/ai-content-lifecycle.md).
`chezmoi apply` runs it in [`run_after_ai-content.sh.tmpl`](../../chezmoi/.chezmoiscripts/run_after_ai-content.sh.tmpl).

```sh
PYTHONPATH=src/python/ai_content python3 -S -B -m ai_content apply \
  --catalog catalog.json --sources sources/ --authored src/chezmoi/.ai-authored/ \
  --output ~/.local/share/<folder> --home ~
```

| Command | Action |
|---|---|
| `build` | Write the `<host>/<marketplace>/` trees to `--output`. It has no `--home` |
| `apply` | Build, then install and remove until each host matches the catalog |

* `--catalog` is the merged `ai` table as JSON. Use `-` for stdin.
* `--sources` holds one `<source>/` folder for each selected source. chezmoi downloads, checks, and extracts them.
* `--authored` holds `<marketplace>/<plugin>/` folders with normal file names. chezmoi does not deploy them.
* The catalog key `rendered` gives the text of each `*.tmpl` file there, by its path below `--authored`.
  The [catalog template](../../chezmoi/.chezmoitemplates/ai/catalog) makes it, because this package cannot render chezmoi templates.
  The package gets the file without the suffix, and omits a file whose text is empty.

The commands build all content in memory first.
The first content error stops the run before a change, with exit status 1.

## Upstream sources

Each `ai.plugins.<name>` table is one pinned archive. All kinds have `installation_method` (`chezmoi_external` or `none`), `hosts`, `repo`, `ref`, `sha256`, and the optional `host`, `url_format`, `version`, and `tag_format`.

The [archive external](../../chezmoi/.chezmoiexternals/ai-archives.toml.tmpl) downloads from the `url_format` of the source.
Without it, the external uses `ai.archive_hosts.<host>.url_format`. The default `host` is `github`.
Both formats can contain `{repo}` and `{ref}`. The archive must be a `.tar.gz` with one top-level folder.

| `kind` | More keys | `select.<name>` keys |
|---|---|---|
| `plugins` (default) | | `hosts`. Without `select`, each plugin is selected |
| `skills` | `skills_root` (default `skills`), or `skill_file` for one file that is the skill | `hosts`, `plugin` |
| `agents` | `agents_root` (default: the top of the archive) | `hosts`. The name is a path below `agents_root` without `.md` |

* A skill with `plugin` goes into that plugin of `ai.authored_plugins`, on each of its hosts. The plugin needs a declaration, but no source folder.
* A skill without `plugin` goes to the skill folder of each host.
* An agent goes to `~/.claude/agents/<source>/` without changes, and to `~/.codex/agents/<source>/` as a TOML role.
  For Antigravity and Cursor, it becomes a skill with the file name as its name.
* The compiler rejects an agent that Codex would ignore: a name of more than 64 characters or a description of more than 1024.
* The compiler rejects a skill folder that has a plugin manifest, because a host can load it as a plugin with hooks.

## Hosts

A declaration means that the item is on. `hosts` says where it goes, and the default is the list of its parent, then `ai.default_hosts`.
`hosts = []` turns a plugin, a skill, an agent, or a marketplace off, and apply removes it. There is no other switch.
The compiler still reads and checks the item, so an unknown name is an error. chezmoi also still downloads the archive; to stop this, set `installation_method = "none"` on the source.

## Marketplaces

Each `ai.marketplaces.<name>` must have an `installation_method`:

| Value | Meaning |
|---|---|
| `authored` | The compiler builds it from `<marketplace>/` in `--authored` |
| `host_download` | Claude Code or Codex downloads it from `source_locator` |
| `preinstalled` | Another tool or person registers it, and `apply` does not change it. `apply` installs only the plugins in its optional `plugins.<plugin>` table, as for `host_download`. Its other keys have no effect |

## Authored marketplaces

| Table | Keys |
|---|---|
| `ai` | `default_hosts` (necessary) |
| `ai.marketplaces.<name>` | `installation_method`, `display_name`, `hosts`, `owner` |
| `ai.authored_plugins.<marketplace>.<plugin>` | `author`, `description`, `hosts`, `skills.<skill>.hosts`, and `codex`, whose optional `display_name`, `long_description`, and `default_prompt` (a list) go to the Codex `interface` |

An unknown key, a value with a wrong type, or a declared plugin without a folder or an upstream skill is an error.
A plugin folder does not need a declaration. To turn it off, declare it with `hosts = []`.
A plugin goes to the hosts that are in its own list and in the list of its marketplace.
A marketplace folder without a plugin folder is an error.

Each host tree has `plugins/<plugin>/` for each selected plugin.
Claude Code and Codex trees also have a marketplace index.
A package has only the content of its host:

* The content of a top-level folder with a host name goes to the top of the package of that host only. For example, `claude/.mcp.json` becomes `.mcp.json`, which Claude Code reads without a manifest field.
* A native manifest of the host replaces the generated one, without a merge, so it must have each field that the host needs. Use it only for a field that the keys and folders above do not give. The compiler leaves out the manifests of other hosts.
  It must be a JSON object with the plugin name, and its `skills` paths must be folders in the package.
* The compiler leaves out Python bytecode, `.DS_Store`, `.evals/`, `.gitignore`, `.gitkeep`, `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `RULE.md`, `*.mdc`, and the README at the top of a plugin.

The version of a generated manifest is `1.0.0+<first 12 characters of the package digest>`.
The author is `author`, or else the marketplace `owner`, or else the marketplace name.

A link must have its target in the same package.

## Install

`apply` prints each change once. A second `apply` with the same catalog prints nothing.
When a host command fails, `apply` reports it, stops work on that host, continues with the other hosts, and exits with status 1.
The next `apply` converges.

* Declared means installed and enabled. `apply` enables a plugin that you disabled.
* `apply` removes a user-scope marketplace or plugin that the catalog does not declare, also one that you added.
  To keep it, declare `ai.marketplaces.<name>` with `installation_method = "preinstalled"`.
* `apply` keeps project-scope plugins, marketplaces that a project-scope plugin uses, built-in marketplaces, and plugins that do not come from a marketplace.
* Declare each plugin that a Claude Code plugin needs as a dependency. `apply` removes an undeclared one.
* For Antigravity, Cursor plugins, direct skills, and agents, `apply` removes only what it installed.
  These hosts have no marketplaces, so `preinstalled` also removes those copies.
* A declared Cursor plugin, skill, or agent folder replaces a folder with the same name, also one that you made.
  `apply` refuses a symlink on the way to the folder.
* `apply` compares the Cursor plugins, skills, and agents on disk. It does not compare the copies that Codex and Antigravity make.
  To replace an edited copy, uninstall the plugin and apply.
* `--skip-host` does not change a host. `--refresh` also updates the marketplaces that hosts download.
  `CHEZMOI_ARGS` gives the same result for `chezmoi apply -R`.

`~/.local/state/dotfiles/ai-content.json` records what `apply` installed. Do not edit this file. A damaged file stops the run.

A `host_download` marketplace has these keys:

| Key | Value |
|---|---|
| `source_locator` | Repository or URL, the same for each host. If the hosts register the marketplace from different addresses, use `preinstalled` with `plugins` |
| `hosts` | `claude`, `codex`. Other hosts cannot register a marketplace, and get nothing |
| `plugins.<plugin>` | `description`, `hosts` |

Claude Code refuses to move a registered marketplace to a new `source_locator`, and `apply` reports the error.
Run `claude plugin marketplace remove <name>` and apply again. This deletes the options, secrets, and data of its plugins.

For a `preinstalled` marketplace, `apply` skips its plugins on a host that has not registered it, and installs them in a later run.
When you remove a plugin from its list, `apply` removes that plugin. It keeps the other plugins of the marketplace.

## Pins

The `sha256` of a source is the trust boundary. chezmoi stops `apply` when an archive has a different digest.
The build does not list the hooks, scripts, or agents of a source, so read the upstream diff before you change a pin.

## Constraints

[`resolve-interpreter.sh`](resolve-interpreter.sh) selects the Python that runs this package during apply: a managed one if present, or the system one.
Use only the standard library, and keep Python 3.8 support.
The package has no process lock. chezmoi stops a second `apply` while one runs, so do not run `ai_content apply` directly at the same time.
