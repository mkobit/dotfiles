# Sandbox isolation

This page states what a guest must protect, and what we measured on SBX `0.57.0`.
For the guest that each agent uses, see [Use SBX as the only guest](../decisions/2026-12-30-sbx-as-the-only-guest.md).
To start one, see the [SBX guide](../../.sbx/README.md).

## Threat

An agent runs commands, edits files, and reads text that other people wrote.
A bad instruction, a bad package, or the vendor program itself can read host files, take credentials, or send code out.

## Requirements

- **No host access.** A guest cannot read the host home, other repositories, private keys, or agent sockets.
- **Network denied by default.** A guest reaches only the hosts that its kits declare.
- **No real credentials.** A guest gets placeholders, or a [short-lived token](sandbox-github-app.md) for one repository. Do not log in inside a guest.
- **Disposable.** Use one guest for each task, and remove it after the work is pushed.
- **Visible from the host.** Do not trust a guest's report of its own work. Review the pull request and the host logs.
- **Few parts.** Use built-in features of SBX. Do not add wrappers.

## Measured results

Probes on 2026-12-21 used one disposable guest.

| | SBX `0.57.0` |
| --- | --- |
| Host home and keys | Absent |
| Host that is not allowed | HTTP 403 from the proxy |
| Network rules | Domain only |
| Denial log after removal | Kept: `sbx policy log NAME --json` |
| Terminal device in the guest | Works |

SBX rules are domain only, so a guest that can reach `github.com` can reach all public repositories.
The token scope is the control for writes.

## SSH agent forwarding

SBX forwards the host SSH agent by default to a guest whose kit requests it. A guest can then sign with the host keys.
[`settings.toml`](../../src/chezmoi/.chezmoidata/ai/agents/sandboxes/sbx/settings.toml) turns this off, and `chezmoi apply` applies it.
A probe on 2026-12-25 showed that a guest then has no agent socket.

SBX cannot read this setting without a Docker sign-in. On a signed-out host, `chezmoi apply` shows a warning and forwarding stays on.
Run `sbx login`, and then `chezmoi apply`, before you create a guest.
If a guest was running, restart the SBX daemon, because an open connection stays active.

## Environment files

An `sbxenv.yaml` can run commands on the host. Read the plan before you approve it in a repository that you do not control.
Never put `${{ env.projectDir }}` in a command. SBX inserts it as raw text, and a probe ran a command from a directory name on the host.
Put an argument in a command only if its `pattern` permits only safe characters.
