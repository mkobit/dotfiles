# ai-content

Builds AI tool content from extracted archives and authored sources, and makes each host hold it.
See the [AI content lifecycle design](../../../docs/designs/ai-content-lifecycle.md).
`chezmoi apply` runs it in [`run_after_ai-content.sh.tmpl`](../../chezmoi/.chezmoiscripts/run_after_ai-content.sh.tmpl).

```sh
PYTHONPATH=src/python/ai_content python3 -S -B -m ai_content plan \
  --catalog catalog.json --sources sources/ --authored authored/ \
  --output ~/.local/share/<folder> --home ~
```

| Command | Action |
|---|---|
| `build` | Write the `<host>/<marketplace>/` trees to `--output`. It has no `--home` |
| `apply` | Build, then install and remove until each host matches the catalog |
| `plan` | Print the changes of `apply`, and write nothing |

* `--catalog` is the merged `ai` table as JSON. Use `-` for stdin.
* `--sources` holds one `<source>/` folder for each selected source. chezmoi downloads, checks, and extracts them.
* `--authored` holds `<marketplace>/<plugin>/` folders in their deployed form, without `dot_` or `exact_` names.

The commands build all content in memory first.
The first content error stops the run before a change, with exit status 1.

## Upstream sources

Each `ai.plugins.<name>` table is one pinned archive. All kinds have `installation_method`, `hosts`, `repo`, `ref`, `sha256`, and the optional `host`, `url`, and `version`.
The [archive external](../../chezmoi/.chezmoiexternals/ai-archives.toml.tmpl) uses `ref`, `sha256`, `host`, and `url`.

| `kind` | Keys | `select.<name>` keys |
|---|---|---|
| `plugins` (default) | | `enabled`, `hosts`. Without `select`, each plugin is selected |
| `skills` | `skills_root` (default `skills`), or `skill_file` for one file that is the skill | `enabled`, `hosts`, `plugin` |
| `agents` | `agents_root` (default: the top of the archive) | `enabled`, `hosts`. The name is a path below `agents_root` without `.md` |

* A skill with `plugin` goes into that plugin of `ai.authored_plugins`, on each of its hosts. The plugin needs a declaration, but no source folder.
* A skill without `plugin` goes to the skill folder of each host.
* An agent goes to `~/.claude/agents/<source>/` without changes, and to `~/.codex/agents/<source>/` as a TOML role.
  For Antigravity and Cursor, it becomes a skill with the file name as its name.
* The compiler rejects an agent that Codex would ignore: a name of more than 64 characters or a description of more than 1024.
* The compiler rejects a skill folder that has a plugin manifest, because a host can load it as a plugin with hooks.

## Authored marketplaces

The compiler builds each `ai.marketplaces.<name>` that has `authored = true`.

| Table | Keys |
|---|---|
| `ai` | `default_hosts` (necessary), `environment` |
| `ai.marketplaces.<name>` | `authored`, `display_name`, `hosts`, `owner`, `policy` |
| `ai.authored_plugins.<marketplace>.<plugin>` | `author`, `description`, `enabled`, `environments`, `hosts`, `skills.<skill>` |

An unknown key, a value with a wrong type, or a declared plugin without a folder or an upstream skill is an error.
A plugin folder does not need a declaration.
A plugin with `enabled = false`, or with `environments` that do not contain `ai.environment`, is not built. Apply removes it.
A plugin goes to the hosts that are in its own list and in the list of its marketplace.
A marketplace folder without a plugin folder is an error.

Each host tree has `plugins/<plugin>/` for each selected plugin.
Claude Code and Codex trees also have a marketplace index.
A package has only the content of its host:

* A top-level folder with a host name goes only to that host.
* `<host>/skills/<skill>` in the source goes to `skills/<skill>`, only for that host.
* A native manifest of the host replaces the generated one, without changes. The compiler leaves out the manifests of other hosts.
  It must be a JSON object with the plugin name, and its `skills` paths must be folders in the package.
* The compiler leaves out Python bytecode and `.DS_Store` files.

The version of a generated manifest is `1.0.0+<first 12 characters of the package digest>`.
The author is `author`, or else the marketplace `owner`, or else the marketplace name.

A link must have its target in the same package.

## Install

`apply` prints each change once. A second `apply` with the same catalog prints nothing.
When a host command fails, `apply` reports it, stops work on that host, continues with the other hosts, and exits with status 1.
The next `apply` converges.

* Declared means installed and enabled. `apply` enables a plugin that you disabled.
* `apply` removes a user-scope marketplace or plugin that the catalog does not declare, also one that you added.
  To keep it, declare `ai.marketplaces.<name>` with `policy = "ignore"`.
* `apply` keeps project-scope plugins, marketplaces that a project-scope plugin uses, built-in marketplaces, and plugins that do not come from a marketplace.
* Declare each plugin that a Claude Code plugin needs as a dependency. `apply` removes an undeclared one.
* For Antigravity, Cursor plugins, direct skills, and agents, `apply` removes only what it installed.
  These hosts have no marketplaces, so `policy = "ignore"` also removes those copies.
* A declared Cursor plugin, skill, or agent folder replaces a folder with the same name, also one that you made.
  `apply` refuses a symlink on the way to the folder.
* `apply` compares the Cursor plugins, skills, and agents on disk. It does not compare the copies that Codex and Antigravity make.
  To replace an edited copy, uninstall the plugin and apply.
* `--skip-host` does not change a host. `--refresh` also updates the marketplaces that hosts download.
  `CHEZMOI_ARGS` gives the same result for `chezmoi apply -R`.

`~/.local/state/dotfiles/ai-content.json` records what `apply` installed. Do not edit this file. A damaged file stops the run.

A marketplace that a host downloads is an `ai.marketplaces.<name>` table with these keys:

| Key | Value |
|---|---|
| `source_locator` | Repository or URL |
| `hosts` | `claude`, `codex`. Other hosts cannot register a marketplace, and get nothing |
| `plugins.<plugin>` | `description`, `enabled`, `environments`, `hosts` |

Claude Code refuses to move a registered marketplace to a new `source_locator`, and `apply` reports the error.
Run `claude plugin marketplace remove <name>` and apply again. This deletes the options, secrets, and data of its plugins.

[`migrate.py`](ai_content/migrate.py) is temporary. It rejects old catalog keys, converts the first state format, and names the files of the earlier plugin bridge to delete.

## Pins

The `sha256` of a source is the trust boundary. chezmoi stops `apply` when an archive has a different digest.
The build does not list the hooks, scripts, or agents of a source, so read the upstream diff before you change a pin.

## Constraints

[`resolve-interpreter.sh`](resolve-interpreter.sh) selects the Python that runs this package during apply: a managed one if present, or the system one.
Use only the standard library, and keep Python 3.8 support.
The package has no process lock. chezmoi stops a second `apply` while one runs, so do not run `ai_content apply` directly at the same time.
