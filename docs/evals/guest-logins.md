# Membership logins in guests

This page shows which disposable guest can run each agent with a membership login and no API key.
You set up each login one time on the host. Do not log in inside a guest.

| | Codex | Claude Code | Antigravity CLI (`agy`) |
| --- | --- | --- | --- |
| Result, 2026-12-24 | Pass | Pass | Not tested |
| Guest | SBX 0.57.0 | OpenShell 0.1.12 MicroVM. SBX 0.57.0 also passes, 2026-12-30 | None |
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

## Set up the Claude Code login

Do this one time for SBX, and again each year:

1. Run `claude setup-token` on the host, and copy the token.
2. Run this in your own terminal, and paste the token:

   ```zsh
   t=; vared -p 'Paste token: ' t; print -rn -- "${t//[[:space:]]/}" | sbx secret set-custom --host api.anthropic.com --header Authorization --env CLAUDE_CODE_OAUTH_TOKEN --value-stdin; unset t
   ```

Each SBX guest then gets a placeholder in `CLAUDE_CODE_OAUTH_TOKEN`. SBX replaces it only in requests to `api.anthropic.com`.
Start Claude Code with `sbx env run --env-arg agent=claude`.

On 2026-12-30, Claude Code 2.1.352 passed one task and one interactive session in a clone of this repository. A search of the guest found no real token.
Evals still run Claude Code in OpenShell.

## Limits

- **SBX adds its own `~/.codex/AGENTS.md` to a Codex guest.** The text is the same in each trial, but it is not part of the case.
- **The built-in `claude` agent of SBX does not accept this login.** The request reaches the API without the token and fails with status 401. The `codex` and `shell` agents pass it on, so [`~/.sbxenv.yaml`](../../src/chezmoi/dot_sbxenv.yaml) adds Claude Code to the `codex` agent. [Upstream report](https://github.com/docker/sbx-releases/issues/601#issuecomment-7324471622)
- **`chezmoi apply` sets up only the Codex login.** `sbx secret set anthropic --oauth` fails for local sandboxes. [SBX issue 997](https://github.com/docker/sbx-releases/issues/997)
- **`agy` is deferred.** Trials run on the host, so the boundary is weaker than a guest: `agy` can read host files and loads global skills and rules. Test it in its own guest after the upstream login problems are fixed. [Antigravity CLI issue 479](https://github.com/google-antigravity/antigravity-cli/issues/479)
