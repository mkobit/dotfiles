# ai-content

Builds AI tool content from pinned archives and authored sources.
See the [AI content lifecycle design](../../../docs/designs/ai-content-lifecycle.md).
`chezmoi apply` runs it in [`run_after_ai-content.sh.tmpl`](../../chezmoi/.chezmoiscripts/run_after_ai-content.sh.tmpl).

```sh
PYTHONPATH=src/python/ai_content python3 -S -B -m ai_content build \
  --catalog catalog.json --archives archives/ --locks locks/ --output packages/ --authored authored/
```

* `--catalog` is the merged `ai` table as JSON. Use `-` for stdin.
* `--archives` holds one `<source>.tar.gz` for each selected source.
* `--locks` holds one committed `<source>.json` for each source.
* `--output` receives `<host>/<marketplace>/` trees.
* `--authored` is optional. It holds `<marketplace>/<plugin>/` folders in their deployed form, without `dot_` or `exact_` names.

The command prints a JSON report with the path, digest, pins, and plugins of each package, and with the folders of direct skills and agents, which only `apply` writes.
A source that fails is in `errors`, and the exit status is 1.
Its last good trees stay, and the other sources continue.

The command does not delete the tree of a source that you no longer declare, because a host can still have it registered.

## Upstream sources

Each `ai.plugins.<name>` table is one pinned archive. All kinds have `installation_method`, `enabled`, `policy`, `hosts`, `repo`, `ref`, `sha256`, and the optional `host`, `url`, and `version`.
The `repo` and a 40-character `ref` are necessary also with a `url`.

| `kind` | Keys | `select.<name>` keys |
|---|---|---|
| `plugins` (default) | | `enabled`, `hosts`, `policy`. Without `select`, each plugin is selected |
| `skills` | `skills_root` (default `skills`), or `skill_file` for one file that is the skill | `enabled`, `hosts`, `plugin` |
| `agents` | `agents_root` (default: the top of the archive) | `enabled`, `hosts`. The name is a path below `agents_root` without `.md` |

* A skill with `plugin` goes into that plugin of `ai.authored_plugins`, on each of its hosts. The plugin needs a declaration, but no source folder.
* A skill without `plugin` goes to the skill folder of each host.
* An agent goes to `~/.claude/agents/<source>/` without changes, and to `~/.codex/agents/<source>/` as a TOML role.
  For Antigravity and Cursor, it becomes a skill with the file name as its name.
* The compiler rejects an agent that Codex would ignore: a name of more than 64 characters or a description of more than 1024.
* When a skill source fails, the authored marketplace that uses it keeps its last good tree.
* The compiler rejects a skill folder that has a plugin manifest, because a host can load it as a plugin with hooks.
* A skill source with `policy = "ignore"` can have only skills without `plugin`.

## Authored marketplaces

With `--authored`, the compiler builds each `ai.marketplaces.<name>` that has `authored = true`.
It skips the other marketplaces.
One authored marketplace is one source, with the name `ai.marketplaces.<name>` in the report, and `pins` is `null`.

| Table | Keys |
|---|---|
| `ai` | `default_hosts`, `environment` |
| `ai.marketplaces.<name>` | `authored`, `display_name`, `hosts`, `order`, `owner`, `policy` |
| `ai.authored_plugins.<marketplace>.<plugin>` | `author`, `description`, `enabled`, `environments`, `host_dirs`, `hosts`, `policy`, `skills.<skill>` |

An unknown key, a value with a wrong type, or a declared plugin without a folder or an upstream skill is an error.
A plugin folder does not need a declaration.
A plugin with `policy = "remove"` is not built.
A plugin with `policy = "ignore"` stays in the package, because Claude Code reads the package in place. It gets new content there, but the installer does not change its installed copies.
A marketplace folder without a plugin folder is an error.

Each host tree has `plugins/<plugin>/` for each selected plugin.
Claude Code and Codex trees also have a marketplace index.
A package has only the content of its host:

* `host_dirs.<host>` makes that folder the package of the host. Other hosts do not get it.
  It cannot be `skills` or the name of a different host.
  If it is not `<host>`, the plugin cannot also have `<host>/` content or a manifest of that host at its root.
* A top-level folder with a host name goes only to that host.
* `<host>/skills/<skill>` in the source goes to `skills/<skill>`, only for that host.
* A native manifest of the host replaces the generated one, without changes. The compiler leaves out the manifests of other hosts.
  It must be a JSON object with the plugin name, and its `skills` paths must be folders in the package.
* The compiler leaves out the files that `chezmoi apply` does not deploy, such as the plugin `README.md`, `AGENTS.md` files, `.evals` folders, and Python bytecode.

The version of a generated manifest is `1.0.0+<first 12 characters of the package digest>`.
The author is `author`, or else the marketplace `owner`, or else the marketplace name.

Links and file names get the same checks as in an archive.
Each link in a package must also have its target in that package.

When a host has no plugins left, its old tree stays.
`apply` unregisters and deletes it.

## Install

`apply` builds, then makes each host hold the declared marketplaces and plugins.
`plan` prints the same changes and writes nothing. `verify` only reads files and compares them with the records.

```sh
PYTHONPATH=src/python/ai_content python3 -S -B -m ai_content plan \
  --catalog catalog.json --archives archives/ --locks locks/ --authored authored/ \
  --output ~/.local/share/<folder> --home ~
```

* The records are in `~/.local/state/dotfiles/ai-content.json`. Do not edit this file. A damaged file stops the run.
* `apply` removes a user-scope marketplace or plugin that the catalog does not declare, also one that you added.
  To keep it, declare `ai.marketplaces.<name>` with `policy = "ignore"`.
* A source with `policy = "ignore"` protects only the items that have a record.
* `apply` keeps project-scope plugins, plugins that do not come from a marketplace, and plugins that a declared Claude Code plugin needs.
* When a source does not build, `apply` keeps its items, installs the other sources, and removes nothing until each source builds.
* When a plugin does not install, `apply` keeps an owned plugin with the same name from a different marketplace.
* A new `source_locator` replaces the registration. `apply` finds a change only for a marketplace that it registered.
  Claude Code refuses to move a registered marketplace to a remote source, so `apply` then reports the command that you must run.
* `apply` removes nothing from a host when its lists are not readable or the catalog is empty.
* A plugin that you disabled stays disabled. Codex gets its update after you enable it.
* Antigravity and Cursor read a plugin folder by name. A folder without a record stays when its content is different.
* The folders of direct skills and agents have records too. `apply` takes over a folder without a record only when its content is the same.
* `--skip-host` keeps a host and its records unchanged. `--refresh` also updates the marketplaces that hosts download.

A marketplace that a host downloads is an `ai.marketplaces.<name>` table with these keys:

| Key | Value |
|---|---|
| `source_type` | `public`, `internal`, or `host-provided`, for a marketplace that the host registers itself |
| `source_locator` | Repository or URL. Not for `host-provided` |
| `hosts` | `claude`, `codex` |
| `plugins.<plugin>` | `description`, `enabled`, `environments`, `hosts`, `order`, `policy` |

`verify` does not read the Codex configuration, so it does not find a plugin that Codex no longer has registered.

`apply` and `plan` also read `CHEZMOI_ARGS`, so `chezmoi apply -R` works like `--refresh`.
The first run on a machine takes the records of the earlier plugin bridge, and deletes its trees when no host uses them. An old catalog key stops the run.

## Locks

A lock holds the archive digest and each item that can run code, grant access, or instruct an agent.
The build stops for a source when its archive does not match its lock, and keeps the last good tree.
For plugins, the inventory covers the complete archive, so a change of hosts or selected plugins does not need a new lock.
For skills and agents, it covers each name in `select`, also when it is not enabled. A new agent, or a new skill with scripts, needs a new lock.
A manifest key that [`inventory.py`](ai_content/inventory.py) does not know is an error.

The inventory finds files that a configuration names as a path. It cannot find each form.
For example, it does not record a file without a suffix that `cd lib && sh run` starts.
The archive digest changes with each change, so read the upstream diff also when the inventory stays the same.

After you change a pin, write the locks and review their diff:

```sh
mise run ai:lock
git diff src/chezmoi/.ai-lock/
```

`mise run check:ai-locks` compares each source with its lock. CI runs it.
For an overlay source tree, run `python scripts/ai_locks.py lock --source <directory>` with Python 3.11 or later.

## Constraints

[`resolve-interpreter.sh`](resolve-interpreter.sh) selects the Python that runs this package during apply: a managed one if present, or the system one.
Use only the standard library, and keep Python 3.8 support.
Do not call `tarfile` extraction methods: Python 3.8 has no dependable extraction filters.
