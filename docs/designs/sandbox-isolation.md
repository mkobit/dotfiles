# Sandbox isolation

This page states what a guest must protect, and what we measured on SBX `0.57.0` and OpenShell `0.1.12`.
For the guest that each agent uses, see [Use a guest for local agent work](../decisions/2026-12-29-guests-for-local-agent-work.md).
To start one, see the [SBX guide](../../.sbx/README.md) or the [OpenShell runbook](../openshell-bootstrap.md).

## Threat

An agent runs commands, edits files, and reads text that other people wrote.
A bad instruction, a bad package, or the vendor program itself can read host files, take credentials, or send code out.

## Requirements

- **No host access.** A guest cannot read the host home, other repositories, private keys, or agent sockets.
- **Network denied by default.** A guest reaches only the hosts that its kits or providers declare.
- **No real credentials.** A guest gets placeholders, or a [short-lived token](sandbox-github-app.md) for one repository. Do not log in inside a guest.
- **Disposable.** Use one guest for each task, and remove it after the work is pushed.
- **Visible from the host.** Do not trust a guest's report of its own work. Review the pull request and the host logs.
- **Few parts.** Use built-in features of SBX and OpenShell. Do not add wrappers.

## Measured differences

Probes on 2026-12-21 used one disposable guest for each runtime.

| | SBX `0.57.0` | OpenShell `0.1.12` |
| --- | --- | --- |
| Host home and keys | Absent | Absent |
| Host that is not allowed | HTTP 403 from the proxy | Connection fails |
| Network rules | Domain only | Host, path, method, and program |
| Denial log after removal | Kept: `sbx policy log NAME --json` | Lost. Save `openshell logs NAME --source sandbox` first |
| Terminal device in the guest | Works | `pty.openpty()` fails |

SBX rules are domain only, so a guest that can reach `github.com` can reach all public repositories.
The token scope is the control for writes.

## SSH agent forwarding

SBX forwards the host SSH agent by default to a guest whose kit requests it. A guest can then sign with the host keys.
[`settings.toml`](../../src/chezmoi/.chezmoidata/sbx/settings.toml) turns this off, and `chezmoi apply` applies it.
A probe on 2026-12-25 showed that a guest then has no agent socket.

SBX cannot read this setting without a Docker sign-in. On a signed-out host, `chezmoi apply` shows a warning and forwarding stays on.
Run `sbx login`, and then `chezmoi apply`, before you create a guest.
If a guest was running, restart the SBX daemon, because an open connection stays active.

## Environment files

An `sbxenv.yaml` can run commands on the host. Read the plan before you approve it in a repository that you do not control.
Never put `${{ env.projectDir }}` in a command. SBX inserts it as raw text, and a probe ran a command from a directory name on the host.
Put an argument in a command only if its `pattern` permits only safe characters.
