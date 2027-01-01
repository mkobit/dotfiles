# Use SBX as the only guest

`agy` also runs in SBX now: see [Run agy in SBX](2027-01-01-run-agy-in-sbx.md). That replaces decision 4.

## Decision

1. **SBX is the only guest tool.** Start it with `sbx env run` from any repository.
2. **OpenShell goes away for now.** The Claude Code evals passed in SBX on 2026-12-30, so OpenShell, its image, and its CI workflow are deleted.
3. **Use what SBX provides**: its launch file and kits. Do not build an image pipeline or a wrapper command.
4. **`agy` stays on the host** with approvals on.

| Agent | Where | Start |
| --- | --- | --- |
| Codex | SBX | `sbx env run` |
| Claude Code | SBX | `sbx env run --env-arg agent=claude`, after the [login setup](../evals/guest-logins.md#set-up-the-claude-code-login) |
| Codex and Claude Code evals | SBX. A Claude Code case passed on 2026-12-30 | [Eval guide](../evals/run-skill-eval.md#guest-trials) |
| Antigravity CLI (`agy`) | Host | `agy` |

These rules do not change: [clone in the guest, mount no host files](2026-12-29-guests-for-local-agent-work.md#decision), and keep model logins on the host.

## Reasons

- Claude Code now works in SBX with a membership token, so OpenShell had no job except the evals. [Test results](../evals/guest-logins.md)
- We were held at OpenShell `0.1.12`, because later core releases have no VM driver. That version has two critical advisories, fixed in `0.1.13`: `GHSA-g344-x5pr-jph6` and `GHSA-3wpq-8cfx-pc7f`.
- OpenShell needed a custom image, an image workflow, and a long setup. The owner wants fewer custom parts.

## What we give up

- **Network rules for one action.** OpenShell can block a merge request. SBX permits or blocks a full domain, so a guest with an `author` token can merge.
- **A guest for `agy`.** It passed a test in OpenShell on 2026-12-30. It is not tested in SBX.
- **A second tool.** `sbx env` is experimental, and SBX is a Docker product.

## Revisit

- OpenShell has a stable release with VM isolation, needs no custom image, and starts an agent as easily as `sbx env run`: compare it with SBX again. All three must be true. Get the old files from Git history: commit `7bc07ca8` still has them.
- `agy` works in SBX with a host login: move it there.
- SBX removes `sbx env`, or stops accepting custom secrets for Claude Code: compare the options again.

Beads: `dotfiles-8sv.33` (Claude Code in SBX), `dotfiles-8sv.37` (evals), `dotfiles-8sv.38` (delete OpenShell), `dotfiles-8sv.39` (OpenShell conditions, one gate for each), `dotfiles-8sv.36` (`agy`).
