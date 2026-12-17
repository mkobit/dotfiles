# Explain and deploy changes across dotfiles repositories

- **Status:** Draft for design review.
- **Author:** Mike Kobit.

An agent can research upstream changes and prepare a dotfiles edit through chat.
It is harder to explain what a machine will receive after it combines the base with an overlay.
Source revisions, init data, host rules, downloads, and script triggers can all change the result.

Keep Git as the record of intended changes. Keep chezmoi as the renderer and deployer during the first phase.
For a proposed change, the operator needs to know why it belongs in one repository, what each host would receive, and what a live check must confirm.
A preview that assembles source, fetches assets, or probes the host must show those effects.
A preview must not apply to the live destination or run a host mutation script.
If input is missing or changed since a preview, the operator must know which results are unknown or stale.

See the [standalone dotfiles design](standalone/README.md) for a separate Rust library proposal, with example rules and a decision log.

## Topics for review

Each topic states the current evidence, a case for review, and the questions that case can answer.

| Topic | Question it owns |
| --- | --- |
| [Research and agent skills](topics/research-and-agent-skills.md) | How does a finding from chat become a source edit and a skill that an agent can use? |
| [Overlay data and plugins](topics/overlay-data-and-plugins.md) | Which values and plugin files did the base and overlay contribute, and which won? |
| [Host choices and execution timing](topics/host-choices-and-execution-timing.md) | Which host facts select an action, and which operation starts it? |
| [Python dependencies](topics/python-dependencies.md) | Which operations use the workspace lock, and how do packages reach each host? |
| [CLI selection](topics/cli-selection.md) | Which tools belong in the base, and what happens when a host skips or removes one? |
| [File ownership and recovery](topics/file-ownership-and-recovery.md) | What must the current owner prove about removal and recovery before we consider a new owner? |

## Phases and decision points

| Phase | Proposal | Decision before advancing |
| --- | --- | --- |
| 0: Review the design | Review the cases and the proposed behavior. | Agree which questions need answers before implementation. |
| 1: Explain the current stack | Compare existing commands with a read-only report on one fixture. Use the base alone and with one synthetic overlay. | Keep the current assembly if a reader can find the inputs, predict the result, and identify unknowns. |
| 2: Make overlay intent explicit | If the report exposes ambiguous or silent behavior, consider explicit add, replace, and exclude rules while keeping chezmoi. | Require a clear result for a renamed base key, a stale revision, and an explicit exclusion. |
| 3: Revisit file ownership if needed | Consider separate ownership for one target root if the earlier phases cannot explain or safely manage removal and recovery. | Demonstrate no overlapping writers and a safe retry after interruption before proposing migration. |

The first review does not choose a new binary, language, or module system.
It does not cover eval runners, unattended apply, or rollout to live machines.

## Alternatives and review questions

A lookup guide could explain the existing commands. A report could show the choices for a specific host.
Replacing assembly or convergence could make inputs and ownership explicit, but would add migration and retry risks.

Which case would show that a guide is sufficient, or that the current rules cannot express the intended result?
What evidence would make a host preview trustworthy?
Which failure would justify a change in ownership?
