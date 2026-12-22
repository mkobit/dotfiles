# ai-content

Builds AI tool content from pinned archives.
See the [AI content lifecycle design](../../../docs/designs/ai-content-lifecycle.md).
`chezmoi apply` does not use this package yet.

```sh
PYTHONPATH=src/python/ai_content python3 -S -B -m ai_content build \
  --catalog catalog.json --archives archives/ --output packages/
```

* `--catalog` is the merged `ai` table as JSON. Use `-` for stdin.
* `--archives` holds one `<source>.tar.gz` for each selected source.
* `--output` receives `<host>/<marketplace>/` trees.

The command prints a JSON report with the path, digest, pins, and plugins of each package.
A source that fails is in `errors`, and the exit status is 1.
Its last good trees stay, and the other sources continue.

The command does not delete the tree of a source that you no longer declare, because a host can still have it registered.
It accepts only `kind = "plugins"`.

## Constraints

Use only the standard library, and keep Python 3.8 support.
Do not call `tarfile` extraction methods: Python 3.8 has no dependable extraction filters.
