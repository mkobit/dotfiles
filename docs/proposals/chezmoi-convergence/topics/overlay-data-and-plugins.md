# Overlay data and plugins

One overlay is sufficient to make the result hard to trace. A source file replacement, a configuration choice, and a plugin filter can affect the same output.
A useful explanation links the result to the input that set it and to each rule that changed it.

## Evidence and cases

The [base init template](../../../../src/chezmoi/.chezmoi.toml.tmpl) supplies host choices. The [authored plugin resolver](../../../../src/chezmoi/.chezmoitemplates/ai/authored-plugins) uses defaults, per-plugin choices, and host support.
The [ignore rules](../../../../src/chezmoi/.chezmoitemplates/ai/plugin-ignore) and [bridge](../../../../src/chezmoi/.chezmoitemplates/ai/plugin-bridge) turn those choices into file and registration decisions.

Compare the base alone with one synthetic overlay that changes a plugin's host list and excludes one skill.
Show which input wins, which hosts receive the plugin files, and which registration actions follow.

For a smaller case, select Watchexec with an overlay before and after the base adds its [catalog entry](../../../../src/chezmoi/.chezmoidata/bin/watchexec.toml).
The [external renderer](../../../../src/chezmoi/dot_local/bin/.chezmoiexternals/bins.toml.tmpl) iterates over catalog entries and then checks the install choice. An install choice alone does not give the renderer an artifact to select.

## Open questions

- Can the current commands distinguish a missing catalog entry from an explicit exclusion?
- Where do we need separate add, replace, and exclude operations? What happens when an overlay removes its override?
- Which changes to a base key should stop resolution, and which can safely fall back to a default?
