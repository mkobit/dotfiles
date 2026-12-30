# Close unmerged sandbox work

## Context

Several OpenShell and Docker Sandbox (SBX) branches stayed open after `main` took a different path or a squash merge.
An audit on 2026-12-23 compared each branch with `main` at [`78db59bf`](https://github.com/mkobit/dotfiles/commit/78db59bf).
The audit also read one group dispatch prototype that was never committed.

## Decision

Close the branches in this table. Port no code from them.

| Work | State on `main` |
| --- | --- |
| `feat/sbx-rearch`, `feat/sbx-rearch-verify`, `docs/sbx-rearch-handoff` | The [SBX environment](../../.sbx/README.md), [kit design](https://github.com/mkobit/dotfiles/blob/7dfa3860/docs/designs/sandbox-sbx-kit.md), and `agent-workflows` skills replaced this implementation. [PR #1014](https://github.com/mkobit/dotfiles/pull/1014) is closed. |
| `feat/openshell-dispatch`, `feat/openshell-group-trial`, the group prototype | Native OpenShell commands and templates replaced the dispatcher. [PR #1337](https://github.com/mkobit/dotfiles/pull/1337) is closed. |
| `feat/openshell-managed-gateway` | The managed MicroVM Gateway replaced the Docker Compose Gateway. [PR #1157](https://github.com/mkobit/dotfiles/pull/1157) |
| `feat/openshell-native-objects`, `archive/openshell-layout`, `archive/openshell-image-checks` | The files are in `src/openshell/`, and Dependabot checks the image pin. [PR #1184](https://github.com/mkobit/dotfiles/pull/1184) |
| `feat/openshell-github-app-writers`, `feat/openshell-agy-dispatch` | Merged. The GitHub delivery wrappers were removed later. [PR #1275](https://github.com/mkobit/dotfiles/pull/1275), [PR #1220](https://github.com/mkobit/dotfiles/pull/1220), [PR #1440](https://github.com/mkobit/dotfiles/pull/1440) |
| `fix/pr-945-global-ignores` | Merged. [PR #945](https://github.com/mkobit/dotfiles/pull/945) |

Pull requests #1014 and #1337 keep the source of the SBX rearchitecture and the dispatcher.
The group prototype has no pull request, so this record keeps its design.

## Group-scoped orchestrator design

The goal was a long-running orchestrator that starts child guests for one group of projects without authority over the host.

### Boundaries

- The host enrolls the group. Each project has a fixed repository, base, image, policy hash, model, checks, and permitted paths.
- The orchestrator guest has no network rules, providers, or credentials.
- The guest can only submit a request and read its status.
- A request has three strings: project, issue, and objective. The host selects all other values.
- The guest writes requests to a private mailbox. The host polls the mailbox, so the guest needs no route to the Gateway.
- The host validates again. It rejects unknown or duplicate fields, large requests, links, special files, and projects outside the group.
- The host limits the number of requests. The trial accepted one child task.

### Delivery

- A child result is only a candidate. The host imports it into a private repository and verifies the parent and changed paths.
- The host binds the human decision to a hash of the delivery checkpoint.
- Before publication, the host confirms that the default branch did not move. It then signs the commit, opens a draft pull request, and confirms the published head.

### Trial result

The orchestrator guest passed policy admission and opened a shell.
The first mailbox poll failed with a Gateway transport error, so the request stayed in the queue.
The host started no child and asked no delivery question.
A separate direct dispatch from the host completed without the mailbox.
Thus, the group design is not proven from end to end.

## Learnings

- Command approval and local Gateway access are separate controls. An allowed command can still fail inside the outer sandbox of an agent.
- One narrow entry point with typed arguments is easier to approve than inline scripts or compound shell commands.
- Treat each routine approval as a rollout defect. Keep approval for changes in authority, policy, and credentials.
- Verify the effective policy of the exact guest, including rules that a provider adds.
- Keep a transport failure separate from a task failure. The dispatcher recovered a finished result without a second model run.
- Use the verified Git ref as the candidate ID. A guest progress record gave a wrong commit ID.
- A sync script that rejects symlink ancestors fails on macOS, where `/tmp` is an alias. Resolve the parent of the declared destination, then check the destination and its descendants.
- Do not keep task plans, progress notes, and work claims on a long-lived feature branch. They became stale before the code could merge.

## Ideas that are not on `main`

These ideas need a new decision and a new change. Do not copy them from the old branches without review.

- Group-scoped orchestrator, as described above.
- Ollama model routes for OpenCode and Pi.
- Managed Codex approval policy and default permissions, with a separate unattended profile.
- Wider command approval for `gh pr create`, `gh pr merge`, a fixed `git push` form, and Docker image listing.
- Skills for architecture scoping, repository bootstrap, and worker handoff.

## Alternative considered

The branches could stay as references.
They are more than 150 commits behind `main`, and their documents describe removed tools.
A later reader could treat them as current instructions.

## Consequences

The listed branches and their worktrees can be deleted.
Commits without a pull request can be lost after deletion.

Revisit the group design when a real workload needs child guests from one long-running orchestrator.
The [sandbox coordination design](https://github.com/mkobit/dotfiles/blob/7dfa3860/docs/designs/sandbox-coordination.md) is the current starting point.
