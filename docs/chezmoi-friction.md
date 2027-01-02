# Chezmoi friction

## Runtime measurements

### Current behavior

A slow `chezmoi apply` can include template processing, external downloads, filters, scripts, and child commands.
The [AI content script](../src/chezmoi/.chezmoiscripts/run_after_ai-content.sh.tmpl) starts a [Python package](../src/python/ai_content/README.md) that builds plugins and calls plugin host commands.
The [archive externals](../src/chezmoi/.chezmoiexternals/ai-archives.toml.tmpl) download the upstream sources of that package.
These operations need separate measurements to identify the cause of a delay.

Chezmoi provides [`--debug`, `--verbose`, and `--progress`](https://www.chezmoi.io/reference/command-line-flags/global/).
Progress output covers external downloads.
The documented [hooks](https://www.chezmoi.io/reference/configuration-file/hooks/) cover commands, Git events, and source-state reads.
The documented events do not include a hook for each script or external.
The interfaces inspected for v2.72.1 did not provide a simple report with elapsed time for each operation.

### Desired behavior

An optional runtime switch should show the active operation and its elapsed time.
The output should identify the script, download, filter, or child command.
A wait for a lock should show the lock path, wait duration, and owner process when that information is available.
A long operation should show that it is still active.
Completion output should show the elapsed time and exit status.
The measurements should work without a terminal and should not require full debug output or script contents.

## Repeated downloads during forced external refresh

### Current behavior

Four `archive-file` entries used the same ZIP URL and SHA-256 checksum, with one archive member per entry.
On chezmoi 2.72.0 and 2.75.0, a clean apply made one HTTP GET and a repeat apply made none.
One `chezmoi apply --refresh-externals` made four GETs for the same ZIP.
A single [filtered archive external](../src/chezmoi/dot_local/.chezmoiexternals/batpipe.toml.tmpl) made one GET during forced refresh and preserved other files in `.local/bin`. [Chezmoi external types](https://www.chezmoi.io/reference/special-files/chezmoiexternal-format/)

### Desired behavior

During one forced refresh, download each archive URL once and reuse the refreshed bytes for all entries that refer to it.
Continue to verify each entry's checksum.

## Source directory mapping

### Current behavior

Each authored plugin is one native source folder under [`exact_authored/`](../src/chezmoi/dot_local/share/dotfiles-ai/exact_authored/), which the AI content script uses to build a package for each host.
Chezmoi renders templates, removes deleted files through `exact_` folders, and shows changes in `chezmoi diff`.
Entries ignored inside an `exact_` folder stay deployed.
`chezmoi diff` does not show the built packages. Apply prints each change to them.

For native entries, the source tree supplies the content, its paths determine the target paths, and file names specify which files to render as templates. [Source state attributes](https://www.chezmoi.io/reference/source-state-attributes/)
Chezmoi has no native declaration to map an ordinary directory in the repository to one or more target directories with separate rules for each target.
The `include` function reads one file at a time, and `exact_` controls which entries can remain in a managed directory. [`include`](https://www.chezmoi.io/reference/templates/functions/include/), [Target types](https://www.chezmoi.io/reference/target-types/)
The [AI content package](../src/python/ai_content/README.md) selects upstream skills from external archives. [External sources](https://www.chezmoi.io/reference/special-files/chezmoiexternal-format/)

### Desired behavior

Declare a mapping from an ordinary directory in the repository to one or more target directories.
Keep content in its repository layout and declare selection, path, and content transformation rules for each target.
Preserve relative paths unless a rule changes them, and preserve executable permissions.
Render selected templates with the normal template data.
An expression language such as CEL could select files or determine target paths.
Remove obsolete files only within the declared managed scope.
Show the planned copies, changes, and removals through normal `chezmoi diff` and `chezmoi apply`.
Avoid a separate file external and child renderer for each local template copy.

## Finding files in the source tree

### Current behavior

A search for `~/.config/example/config.toml` starts with the target name, but the source path could be `dot_config/exact_example/private_config.toml.tmpl`.
Chezmoi uses [source state attributes](https://www.chezmoi.io/reference/source-state-attributes/) in file and directory names to specify how it manages those entries.
A search for the target path can miss the source because prefixes change the path at several levels.

The same path change can break relative Markdown links.
For example, a skill can link to `references/usage.md` after installation, but its source directory contains `exact_references/usage.md`.
The link works in the installed skill and fails in a repository preview.
A link to `exact_references/usage.md` has the opposite problem.

### Desired behavior

Keep content under ordinary names in a layout that makes sense for editing.
Declare the target paths and how to build them separately, so a search can find the source by its name or by the path it produces.
Preserve relative paths within a content tree so the same links work in the repository and after installation.

One idea is to use declarations like [Bazel's BUILD files](https://bazel.build/concepts/build-files), with a language inspired by Starlark.
A rule could copy a file, place a directory tree at a target path, or unpack an archive there.
A separate declaration like [MODULE.bazel](https://bazel.build/external/module) could define named external sources that rules can select and use as inputs.

The design still needs to specify how rules compose for nested directories, how to select and render templates, and how to set file and directory permissions.
It also needs a way to declare secret inputs without putting secret values in the source tree.
