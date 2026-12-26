# Membership logins in guests

This page shows which disposable guest can run each agent with a membership login and no API key.
You set up each login one time on the host. Do not log in inside a guest.

| | Codex | Claude Code | Antigravity CLI (`agy`) |
| --- | --- | --- | --- |
| Result, 2026-12-24 | Pass | Pass | Not tested |
| Guest | SBX 0.57.0 | OpenShell 0.1.12 MicroVM | None |
| Agent version | 0.180.0 | 2.1.355 | |
| Host setup | `sbx secret set openai --oauth` | [Claude Code provider](../openshell-bootstrap.md#provision-the-claude-code-provider) | |
| Login renewal | Automatic | Each year, by hand | |
| Credential in the guest | Placeholder | Placeholder | |
| Host home in the guest | Absent | Absent | |
| Skills loaded | The project skill and Codex built-in skills | The project skill and Claude Code built-in skills | |
| Personal skills or rules loaded | None | None, with an empty `CLAUDE_CONFIG_DIR` | |
| Hosts used | `chatgpt.com`, `github.com`, `mcp-gateway.docker.internal` | `api.anthropic.com` is the only permitted host | |

In each passing guest, one headless turn read a file from the workspace and used a project skill.
In a Claude Code guest, `curl` could not reach `example.com`, `github.com`, or `api.anthropic.com`, because only the `claude` program has network access.

## Limits

- **SBX adds its own `~/.codex/AGENTS.md` to a Codex guest.** The text is the same in each trial, but it is not part of the case.
- **Claude Code does not work in SBX with a membership login set up on the host.** SBX 0.57.0 permits that login only inside the guest: `sbx secret set anthropic --oauth` fails, and for local sandboxes its help permits `--oauth` for `openai` only. With `--cloud` it also permits `anthropic`, but that login is kept in Docker Cloud and does not apply to local sandboxes. It also does not pass on `claude setup-token` tokens. [SBX issue 997](https://github.com/docker/sbx-releases/issues/997) `chezmoi apply` sets up only the Codex login. Use the OpenShell guest for Claude Code.
- **`agy` is deferred.** Trials run on the host, so the boundary is weaker than a guest: `agy` can read host files and loads global skills and rules. Test it in its own guest after the upstream login problems are fixed. [Antigravity CLI issue 479](https://github.com/google-antigravity/antigravity-cli/issues/479)
