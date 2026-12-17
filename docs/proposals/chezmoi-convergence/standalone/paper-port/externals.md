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

The declaration says what we intend to use. The committed lock records the resolved artifacts and digests.
The deployment rule says which member or tree goes where.
The selected profile can choose a mirror or offline cache. The selected bytes must still match the lock.
If a mirror repackages the archive, declare it as a different artifact with its own pin.
Separate fetching from planning. A plan can report unresolved members if it has neither a pinned member manifest nor verified cached contents. It must not assume that an exact tree is complete.

Run this design on single-file releases, archive trees, and separately pinned sources that several rules share.
Keep Starlark code imports local and declared for now. A content dependency is not permission to load and evaluate code from an archive.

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
