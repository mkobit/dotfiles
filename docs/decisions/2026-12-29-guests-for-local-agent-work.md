# Use a guest for local agent work

The choice of guest changed on 2026-12-30. See [Use SBX as the only guest](2026-12-30-sbx-as-the-only-guest.md) for the current decision. The boundary comparison here still applies.

## Context

Agents that run on the host can read the home directory, credentials, and other repositories.
The vendor program itself is not trusted, so a sandbox for shell commands only is not sufficient. The full agent process must run inside the boundary.

Codex and Claude Code can each start a task in a guest with one command.
Interactive work still starts on the host by default, because the guest commands ran only headless tasks.

Remote control of local agents is deferred. Vendor cloud sessions can possibly replace it.

## Decision

1. **Use a guest for repository work**, interactive or unattended. Bypass approvals only in a guest.
2. **Use the host only for work that needs it**: `chezmoi apply`, guest management, and review. Keep approvals on; Claude Code uses auto mode.
3. **Clone in the guest.** Mount no host files. Deliver by branch or pull request.
4. **Select the guest by agent:**

   | Agent | Guest | Start |
   | --- | --- | --- |
   | Codex | SBX | [`sbx env run`](../../.sbx/README.md#start-a-sandbox-for-a-task) from the repository root |
   | Claude Code | OpenShell | [Start Claude Code for a task](../openshell-bootstrap.md#start-claude-code-for-a-task), headless only |
   | Antigravity CLI | None | Upstream login problems block SBX, and OpenShell has no working PTY |

5. **Keep both runtimes, but keep OpenShell small.** SBX is preferred. OpenShell stays only for Claude Code. SBX `0.57.0` accepts a Claude membership only through `/login` in a guest, and we do not [log in inside guests](../evals/guest-logins.md#limits).
6. **Do not build a Bubblewrap launcher now.**

## Boundaries compared

| Boundary | Host files | Network | Kernel | Result |
| --- | --- | --- | --- | --- |
| SBX MicroVM | Absent without a mount | Allowed domains only | Separate | Preferred |
| OpenShell MicroVM | Absent | Allowed host, path, method, and program | Separate | Use for Claude Code |
| Bubblewrap | Hidden by the mount list | All hosts, and host localhost services, in the probe | Shared | Not selected |
| Landlock or systemd | Not tested | Not tested | Shared | Not selected |
| Vendor cloud session | Absent | Set in the vendor account | Vendor machine | Trial for public repositories |

A 2026-12-28 Bubblewrap probe started Claude Code with the host home and Windows drives hidden.
It did not hide the kernel or the host network, and nobody tested the login.
A network filter and a second login would make it a third runtime to maintain, which is why [`sandboxr` was retired](2026-11-21-retire-sandboxr.md).
Containers without a VM also share the kernel, so they give no advantage over the MicroVMs that we have.

## Credentials and network

- Model logins stay on the host. The guest gets a placeholder.
- GitHub access is a [short-lived App token](../designs/sandbox-github-app.md) for one repository.
- SBX denies all hosts that a kit does not declare. See the [network decision](2026-12-23-sbx-deny-all-network-policy.md).
- A guest does not hide the account, the prompts, or the code that the agent reads from the vendor.

## Known gaps

- An SBX `author` token can merge. Only repository rules can stop it.
- SBX filters by domain, so a guest can send data to any permitted domain, such as `github.com`.
- OpenShell stays on `0.1.12`, because later core releases have no VM driver (`dotfiles-g7l.27`).
- Interactive Claude Code in OpenShell is not tested (`dotfiles-8sv.33`).
- Guests do not get personal skills and rules (`dotfiles-hpf.17`).

## Revisit

- SBX accepts a Claude membership login from the host: move Claude Code there, and retire OpenShell if nothing else needs it.
- OpenShell has no stable VM driver and `0.1.12` has a security defect: stop its use, and compare Bubblewrap again.
- Vendor cloud sessions pass their trial: use them for public repositories.

Bead: `dotfiles-hpf.15`.
