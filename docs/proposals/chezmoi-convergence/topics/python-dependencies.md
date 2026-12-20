# Python dependencies

The workspace and installed Python tools have different dependency and execution rules.
A locked workspace check does not show which dependencies a separately installed CLI uses.

## Evidence and case

| Path | Current inputs and trigger |
| --- | --- |
| Workspace checks | [Workspace metadata](../../../../pyproject.toml) and the [uv lock](../../../../uv.lock) define the environment. The [Mise tasks](../../../../.mise/config.toml) use frozen sync for checks. |
| Installed Python CLIs | The [tool catalog](../../../../src/chezmoi/.chezmoidata/local_bin_tools.toml) and [installer](../../../../src/chezmoi/.chezmoiscripts/run_onchange_after_08_install-local-bin-tools.sh.tmpl) select editable packages. Chezmoi uses a change in rendered script content to trigger the installer. |

Compare a lock change, a selected CLI's manifest change, and an unrelated tool's manifest change.
For each, distinguish a change in desired dependencies from a change that would trigger the installer.
The [local check guidance](../../../chezmoi-authoring.md#local-python-checks) describes a separate way to run checks where a host cannot use locked versions.

## Open questions

- Which CLI operations need the exact workspace lock? Which can resolve their own dependencies?
- Can the same artifact choice work on hosts with different package sources?
- Which changes should reinstall a CLI, and which changes affect only workspace checks?
