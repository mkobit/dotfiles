# ai-content

Builds AI tool content from pinned archives and authored sources.
See the [AI content lifecycle design](../../../docs/designs/ai-content-lifecycle.md).
`chezmoi apply` does not use this package yet.

```sh
PYTHONPATH=src/python/ai_content python3 -S -B -m ai_content build \
  --catalog catalog.json --archives archives/ --locks locks/ --output packages/ --authored authored/
```

* `--catalog` is the merged `ai` table as JSON. Use `-` for stdin.
* `--archives` holds one `<source>.tar.gz` for each selected source.
* `--locks` holds one committed `<source>.json` for each source.
* `--output` receives `<host>/<marketplace>/` trees.
* `--authored` is optional. It holds `<marketplace>/<plugin>/` folders in their deployed form, without `dot_` or `exact_` names.

The command prints a JSON report with the path, digest, pins, and plugins of each package.
A source that fails is in `errors`, and the exit status is 1.
Its last good trees stay, and the other sources continue.

The command does not delete the tree of a source that you no longer declare, because a host can still have it registered.
For upstream sources, it accepts only `kind = "plugins"`.

## Authored marketplaces

With `--authored`, the compiler builds each `ai.marketplaces.<name>` that has `authored = true`.
It skips the other marketplaces.
One authored marketplace is one source, with the name `ai.marketplaces.<name>` in the report, and `pins` is `null`.

| Table | Keys |
|---|---|
| `ai` | `default_hosts`, `environment` |
| `ai.marketplaces.<name>` | `authored`, `display_name`, `hosts`, `order`, `owner`, `policy` |
| `ai.authored_plugins.<marketplace>.<plugin>` | `author`, `description`, `enabled`, `environments`, `host_dirs`, `hosts`, `policy`, `skills.<skill>` |

The compiler also accepts `source`, `source_locator`, `source_type`, and `trust_class` on a marketplace, but does not use them.
An unknown key, a value with a wrong type, or a declared plugin without a folder is an error.
A plugin folder does not need a declaration.
The compiler builds only the plugins with `policy = "install"`, which is the default.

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
The installer (`dotfiles-6w9.12`) must unregister and delete it.

## Locks

A lock holds the archive digest and each item that can run code, grant access, or instruct an agent.
The build stops for a source when its archive does not match its lock, and keeps the last good tree.
The inventory covers the complete archive, so a change of hosts or selected plugins does not need a new lock.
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

Use only the standard library, and keep Python 3.8 support.
Do not call `tarfile` extraction methods: Python 3.8 has no dependable extraction filters.
