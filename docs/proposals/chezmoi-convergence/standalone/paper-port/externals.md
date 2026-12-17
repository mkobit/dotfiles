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

## Prune unused downloads and retire installed files

In chezmoi 2.73.2, changing an external's URL kept both downloads in the cache. Removing the declaration left the installed file in place and stopped managing it. An explicit [`.chezmoiremove` entry](https://www.chezmoi.io/reference/special-files/chezmoiremove/) removed the file and left the cached downloads in place. An [exact archive](https://www.chezmoi.io/reference/special-files/chezmoiexternal-format/) can clean up members while it still owns the directory. These are separate cleanup jobs.

For [Q23](../questions/q23.md), try this lifecycle:

- **Catalog:** Report artifacts with no consumers in the profiles we checked. Show which profiles were checked. Leave declarations and lock entries for the maintainer to edit.
- **Cache:** Use a separate prune preview. Show the unused digests, paths, and bytes that pruning can recover. Retain anything needed by a known profile, a retained lock, or an active run. Keep entries when the tool cannot account for other consumers of a shared cache. Pruning needs no network access and changes only the cache.
- **Installed files:** Put retirement in the normal deployment plan. Use the record of what the tool installed to propose removal of an unchanged file that no selected rule owns. Report a conflict if the file changed locally. If the tool cannot prove ownership, leave the file in place. Apply the same ownership checks as for [exact directories](exact-directories.md).

For example, update a tool from v1 to v2 while an offline profile still pins v1. The cache preview must keep both versions. When that last v1 reference goes away, the preview can offer to remove v1. If the deployment later drops the tool, the deployment plan must show its installed path separately. A cache prune must leave that path alone, even if the download has no consumers.
