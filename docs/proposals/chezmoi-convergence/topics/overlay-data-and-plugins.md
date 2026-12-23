# Overlay data and plugins

One overlay is sufficient to make the result hard to trace. A source file replacement, a configuration choice, and a plugin filter can affect the same output.
A useful explanation links the result to the input that set it and to each rule that changed it.

## Evidence and cases

The [base init template](../../../../src/chezmoi/.chezmoi.toml.tmpl) supplies host choices. The [catalog parser](../../../../src/python/ai_content/ai_content/catalog.py) combines defaults, per-plugin choices, and host support, and rejects unknown keys.
The [`ai_content` package](../../../../src/python/ai_content/README.md) then builds the files and registers the plugins. Before [#1479](https://github.com/mkobit/dotfiles/pull/1479), templates and a bridge script did this.

File names decided one conflict without a message.
In a test with chezmoi 2.72.0, an overlay value in `.chezmoidata/ai/overlay.toml` lost to a base value in `.chezmoidata/ai/plugins/`, because data files merge in path order.
A value in the config `[data]` table always won. [#1494](https://github.com/mkobit/dotfiles/pull/1494) tells overlays to change base items there, but nothing reports a value that lost.

Compare the base alone with one synthetic overlay that changes a plugin's host list and excludes one skill.
Show which input wins, which hosts receive the plugin files, and which registration actions follow.

For a smaller case, select Watchexec with an overlay before and after the base adds its [catalog entry](../../../../src/chezmoi/.chezmoidata/bin/watchexec.toml).
The [external renderer](../../../../src/chezmoi/dot_local/bin/.chezmoiexternals/bins.toml.tmpl) iterates over catalog entries and then checks the install choice. An install choice alone does not give the renderer an artifact to select.

## Open questions

- Can the current commands distinguish a missing catalog entry from an explicit exclusion?
- Where do we need separate add, replace, and exclude operations? What happens when an overlay removes its override?
- Which changes to a base key should stop resolution, and which can safely fall back to a default?
