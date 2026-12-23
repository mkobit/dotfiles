---
title: Select deployment effects in one place
status: draft
questions: [Q06, Q10]
---

# Select deployment effects in one place

The base can define an install or script that makes sense on a personal host.
An overlay can need the same definition, a preinstalled tool, or no action at all.
Today, the [base tool selections](https://github.com/mkobit/dotfiles/blob/83e12a8372a86fc557c67e0141b1547365e7407f/src/chezmoi/.chezmoi.toml.tmpl) and [installer](https://github.com/mkobit/dotfiles/blob/83e12a8372a86fc557c67e0141b1547365e7407f/src/chezmoi/.chezmoiscripts/run_onchange_after_08_install-local-bin-tools.sh.tmpl) split some of these decisions between rendered config and scripts.
The replacement should let the composition select what runs. A base implementation should not need to know which overlays use it.

## Trial syntax

The base defines a package install, a plugin registration action, and a pinned binary placement.
A standalone profile can select all three.
An overlay has its own profile and selects only what that host needs:

```toml
# Example overlay profile. Names are illustrative.
[profiles.workstation]
activate = ["base:editor-plugin-registration", "base:watchexec"]
provided = ["base:local-python-tools"]
```

The profile is the choice of *what runs*. The action or installer describes *how it works*.
The resource still states requirements that apply everywhere, such as a supported OS or an artifact pin.
An explicitly selected resource whose requirements are unmet has a separate plan result from one the profile did not select.
The `provided` entry makes no install or removal claim. If another selected action needs that tool, the plan says whether it was found.

Use resource names as the default selection names.
A documented group can reduce repetition, but adding a future effect to a selected group must be visible as a change in what can run.
Do not silently activate an action just because another selected resource depends on it. Report the inactive prerequisite so the profile author can choose. See the [action graph case](action-graph.md) for ordering and retry.
Apply this model to installs that are file placements as well as scripts. Otherwise a new binary download can bypass the policy just because it uses `place`.

## Paper outcomes

| Change | Base standalone profile | Existing overlay profile |
| --- | --- | --- |
| Base adds a new installer and selects it in its standalone profile. | Plan shows the install. | Plan shows the resource as inactive. No script change. |
| Overlay selects the base pinned binary and supplies a mirror. | Base still uses its pinned source. | Plan shows the profile selection and the mirror. The pin is unchanged. |
| An overlay setting disables the install. | Base still selects the install. | Plan names the setting and marks the install inactive. The install does not fetch an artifact, even if the overlay also sets a mirror. |
| Overlay expects a system tool and the tool is missing. | No change to the standalone choice. | Report a missing prerequisite where a selected resource needs it. Do not install it implicitly. |
| Overlay removes a resource it previously selected. | No change to the standalone choice. | Show whether it becomes inactive, needs retirement, or can be removed by its recorded owner. Inactive alone must not imply running an uninstall script. |

The overlay can disable an install without changing its source policy.
If the tool has a record of an earlier managed placement, show it separately.
Disabling the install does not request removal.
See [artifact selection](artifact-selection.md) for the source cases.

## Evidence from the AI catalog

The [catalog schema change](https://github.com/mkobit/dotfiles/pull/1494) uses inherited defaults plus exclusions for plugins, skills, and agents. It gives three points for this comparison:

- **Off must be a value.** Maps merge and lists replace, so an overlay cannot delete an inherited entry. An `activate` list has the opposite problem: an overlay that replaces it must repeat each base name.
- **Use one switch for each question.** `installation_method` says how content arrives, and `hosts` says where it goes. With a separate `enabled` flag, an item could be enabled and have no hosts.
- **Opt in at the download.** A declared item is on, but its archive is off until a profile selects it. A new base archive then does not download on an overlay host. A skill that the base adds from a selected archive does turn on, without a choice by the overlay.

An item that is off still downloads its archive there. Only the switch on the archive stops the fetch.

[D10](../decisions/d10.md) accepts this for content. Only the profile of a machine selects an upstream source.

Compare explicit selection for installs and actions with inherited defaults plus exclusions.
The test is whether a new base operation can ship without adding overlay checks to the base code or silently changing what existing overlay hosts run.
Decide separately which other file placements can inherit by default. The profile should not need to list every config file to control installs and scripts.
