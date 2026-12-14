# Explain and deploy changes across dotfiles repositories

- **Status:** Draft for design review.
- **Author:** Mike Kobit.

## Problem

The user wants to maintain dotfiles through chat.
An agent can research upstream changes, decide which ideas fit, and prepare a source edit.
It is harder to explain what a given machine will receive after it combines the base with an overlay.
Source revisions, init data, platform rules, external downloads, and script triggers can all affect that answer.

This causes two kinds of surprise.
A source change can appear ready but leave the wrong tool, version, or skill on a machine.
A command that looks like inspection can also rebuild source state or fetch an external.
The user needs to know what the agent can conclude from source and what needs a host check.

## Proposed behavior

Keep Git as the record of intended changes. Keep chezmoi as the renderer and deployer during the first phase.
Make the path from a research finding to a host result visible at each step:

| Step | Evidence the user can ask for |
| --- | --- |
| Research | The upstream source and revision, why it matters to this repo, and why to take it now or defer it. |
| Adapt | A reviewable base or overlay edit and the reason that layer owns it. A research note lets a later chat resume the decision. |
| Resolve | Base and overlay revisions, the host facts used, which input won, and which rule selected or excluded the item. |
| Preview | Planned files and actions, their triggers, and any missing input. State which facts or probes were unavailable. |
| Apply and verify | What apply changed, what the host reports, and whether each claim describes a rendered, installed, or loaded result. |

A source read can assemble a tree. A preview that fetches or probes must say so.
A preview must not apply to the live destination or run a host mutation script.
If the required input is missing or unknown, report that condition instead of presenting an incomplete plan as valid.
If the source or init data changes, the earlier preview no longer describes the current inputs.

## Cases that shape the design

- **One tool, two checkouts.** The [Watchexec catalog](../../../src/chezmoi/.chezmoidata/bin/watchexec.toml) provides a version and per-platform hashes. The [external renderer](../../../src/chezmoi/dot_local/bin/.chezmoiexternals/bins.toml.tmpl) also needs an install choice. Test a synthetic overlay that selects the tool before and after the base adds the catalog.
- **One plugin, several hosts.** The [AI deployment guide](../../../src/ai/README.md) distinguishes upstream packages, individual skills, and local plugins. The preview must explain why a skill is present on one host and absent on another. A registration and a skill loaded in a new session require separate evidence.
- **One Python workspace, two execution paths.** The [workspace tasks](../../../mise.toml) use frozen sync. The [CLI installer](../../../src/chezmoi/.chezmoiscripts/run_onchange_after_08_install-local-bin-tools.sh.tmpl) installs editable tools separately. Record which path uses the lock, which package source it uses, and what makes it run.
- **Keep, skip, or remove a CLI.** A layout may depend on an installed command. A workspace task can still use a tool whose standalone install was retired. Show the consumer and distinguish a skipped install from an uninstall.
- **Different host facts and timing.** A laptop and two synthetic remote profiles may agree on platform but differ in artifact source, tool ownership, and permitted actions. Explain read, init, update, apply, and use-time triggers separately.

## Phases and decision points

| Phase | Proposal | Decision before advancing |
| --- | --- | --- |
| 0: Review the design | Review this feature specification and its cases. Set the bounds before any implementation. | Agree which operator questions need answers and which examples establish the problem. |
| 1: Explain the current stack | Compare the output of existing commands with a read-only report on one fixture. Use the base alone and with one synthetic overlay. | Keep the current assembly if a reader can find the inputs, predict the result, and identify unknowns. |
| 2: Make overlay intent explicit | If the report exposes ambiguous or silent behavior, test explicit add, replace, and exclude rules while keeping chezmoi. | Require a clear result for a renamed base key, a stale revision, and an explicit exclusion. |
| 3: Revisit file ownership if needed | Consider separate ownership for one target root only if the earlier phases cannot explain or safely manage removal and recovery. | Demonstrate no overlapping writers and a safe retry after interruption before proposing migration. |

The first review does not choose a new binary, a language, a module system, or a rollout to live machines.
It does not include eval runners or unattended apply.

## Alternatives for review

- **Documentation only.** Add a lookup guide and rely on current commands. It has low cost, but it cannot compute which rules won for a specific host.
- **Explain current behavior first.** Report effective decisions without changing ownership. It tests whether lack of visibility is the main problem. It may expose a real gap that a report cannot fix.
- **Replace assembly or convergence first.** An explicit model could simplify ownership and inputs. It also adds migration and retry risks before the smallest case shows a need.

## Questions for reviewers

1. Where does this design conflate research, source composition, and host effects?
2. Which case would disprove the need for a new overlay rule or convergence engine?
3. What evidence is missing before a user could trust a preview for a specific machine?
4. Which failure or ownership transition should become an explicit requirement before implementation?
