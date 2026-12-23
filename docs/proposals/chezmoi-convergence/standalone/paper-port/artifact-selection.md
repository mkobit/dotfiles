# Select one pinned artifact

The [Watchexec addition](https://github.com/mkobit/dotfiles/pull/1303) gives a public base example.
The base declares a GitHub source and a pin. Only the synthetic overlay declares a private mirror.
The overlay can choose the source separately from whether it selects the install.

| Case | Expected result |
| --- | --- |
| Base only with a supported platform | Select the GitHub source and pin from the base. |
| Overlay selects the install and redirects the source | Identify the overlay as the source of the redirect. Keep the base version, checksum, and install path. |
| Preview does not test whether the host can reach the mirror | Show the selected source as unchecked. |
| Fetch fails from a required mirror | Report a blocked install. Do not fall back to GitHub. |
| Base changes the pin after the overlay redirects the source | Build the mirror address from the new pin. Do not fetch the earlier revision. |
| Overlay disables the install | Explain which overlay setting disabled it. Do not fetch for this install, even if a source override is configured. |
| Overlay selects the install on a supported platform with no lock pin | Name the missing pin and the selecting profile. |
| Mirror returns bytes with a different digest | Reject those bytes. |
| Overlay selects an artifact missing from the base | Name the unresolved reference before apply. |

The [external catalog sketch](externals.md) describes declarations and the lock. The [execution selection sketch](execution-selection.md) describes profile choices.

See [catalog tool variants](catalog-tool-variants.md) for a binary shared by a CI check and an opt-in workstation install.
