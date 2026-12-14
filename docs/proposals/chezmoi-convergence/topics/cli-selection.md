# CLI selection

Keeping a tool's source in the base, selecting it for installation, and calling it from a workflow are separate decisions.
An overlay can change the installation choice without changing the package source.

## Evidence and case

The [tool catalog](../../../../src/chezmoi/.chezmoidata/local_bin_tools.toml) declares local CLI packages, and the [init template](../../../../src/chezmoi/.chezmoi.toml.tmpl) selects an installation method.
The [Zellij layout](../../../../src/chezmoi/dot_config/zellij/layouts/project.kdl.tmpl) calls `termbud` directly. That call is evidence that changing installation could affect another deployed file.
A [retirement change](https://github.com/mkobit/dotfiles/commit/52c3abf427fd65e04c1f5cde2daaf28c37ef266d) added an explicit uninstall entry for a package that the base had already removed.

Compare a command with a deployed caller and a command that a task can run from the workspace.
Check what happens when a host keeps its own copy, skips a managed install, or requests removal of a previously managed copy.

## Open questions

- Which tools should remain base defaults, become overlay choices, or stay available only in the workspace?
- Can the source identify the consumer, and when must direct use remain unknown?
- What evidence confirms that a requested uninstall took effect? See [file ownership and recovery](file-ownership-and-recovery.md).
