# Select one pinned artifact

The [Watchexec addition](https://github.com/mkobit/dotfiles/pull/1303) gives a public base example. Use a synthetic overlay to select a workstation profile and a mirror. The mirror must return the same pinned bytes.

| Case | Expected result |
| --- | --- |
| Base only with a supported platform | Select the base source and pin. |
| Overlay workstation with a supported platform | Select the mirror and keep the same pin. |
| Restricted profile | Leave the install inactive and explain the profile decision. |
| Overlay selects the install on a supported platform with no lock pin | Name the missing pin and the selecting profile. |
| Mirror returns bytes with a different digest | Reject those bytes. |
| Overlay selects an artifact missing from the base | Name the unresolved reference before apply. |

The [external catalog sketch](externals.md) describes declarations and the lock. The [execution selection sketch](execution-selection.md) describes profile choices.

See [catalog tool variants](catalog-tool-variants.md) for a binary shared by a CI check and an opt-in workstation install.
