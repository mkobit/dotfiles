---
title: Externals
status: draft
questions: [Q04, Q23]
---

# Externals

Try an `externals.star` manifest beside the rules, in the spirit of [MODULE.bazel](https://bazel.build/external/module).
Treat it as an input catalog. Listing an artifact must not fetch or install it.

```starlark
# externals.star. Example versions and paths; digests come from the lock.
# The base source is https://github.com/watchexec/watchexec/releases.
archive(
    name="watchexec",
    version="2.8.0",
    variants={
        "darwin-arm64": "watchexec-darwin-arm64.tar.gz",
        "linux-arm64": "watchexec-linux-arm64.tar.gz",
    },
)

# Deployment rules.
place(
    name="watchexec",
    source=external("watchexec", member="watchexec"),
    dest=".local/bin/watchexec",
    mode="0755",
)
```

The base declares the artifact and its public source. The committed lock records the resolved artifacts and digests.
The deployment rule says which member or tree goes where.
An overlay can choose a private mirror for a named base artifact.
Only the overlay declares that mirror. The base needs no template setting for that overlay.
The selected profile can also choose an offline cache. The selected bytes must still match the lock.
If a mirror repackages the archive, declare it as a different artifact with its own pin.
Separate fetching from planning. A plan can report unresolved members if it has neither a pinned member manifest nor verified cached contents. It must not assume that an exact tree is complete.

Run this design on single-file releases, archive trees, and separately pinned sources that several rules share.
Keep Starlark code imports local and declared for now. A content dependency is not permission to load and evaluate code from an archive.

## Select sources for each client

In the [fzf plugin externals](../../../../../src/chezmoi/.chezmoiexternals/fzf-plugins.toml.tmpl), a URL for a pinned ZIP archive was part of the template.
A profile needed a new input in that template before it could select a mirror with a different URL layout.
[Mise URL replacements](https://mise.jdx.dev/url-replacements.html) apply to mise's HTTP client; the [npm backend](https://github.com/jdx/mise/blob/v2026.11.14/src/backend/npm_registry.rs) reads user registry configuration for package requests.
One URL replacement cannot configure both clients.

Try a synthetic profile that selects a ZIP mirror for the two pinned fzf plugins and a different npm registry for a registry package.
Show the selected source, the layer and profile that chose it, and which client will fetch it.
Keep the repository and revision pins fixed.
If another manager owns the client configuration, report that ownership and leave the file alone.
Test both metadata and artifact retrieval when the client makes separate requests.
The registry can return a tarball URL with a different host from the one that served the metadata.

A complete mirror URL goes stale when the pin changes.
The [AI archive external](https://github.com/mkobit/dotfiles/pull/1494) uses a format with `{repo}` and `{ref}` instead, so the address follows the pin.
One format for each archive host, plus an override for one source, covered the synthetic overlay. The pinned digest stayed the same.
A Git marketplace that a host CLI downloads is outside this: it has its own address, its own credentials, and no pin.

## Prune the external download cache

In chezmoi 2.73.2, changing an external's URL kept both downloads in the cache.
Removing the declaration kept both downloads.
[`chezmoi purge`](https://www.chezmoi.io/reference/commands/purge/) removes more than the cache, including the configuration, state, and source directory.

For [Q23](../questions/q23.md), try a preview that lists which cached downloads have no remaining references and how much space pruning would free.
Use the digest in the lock to match each reference to the cached bytes.
A URL change alone does not make a download eligible for pruning if the digest stays the same.

[Bazel's repository cache](https://bazel.build/run/build#repository-cache) reuses downloads by checksum and records the last time it served each file.
It leaves cleanup manual because some downloads may no longer be available upstream.
Try showing the last use and bytes freed for each prune candidate.
An old last-use time alone does not make a referenced download eligible.
Pruning requires an explicit request and changes only the external download cache.
