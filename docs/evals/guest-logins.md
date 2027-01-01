# Membership logins in guests

This page shows which disposable guest can run each agent with a membership login and no API key.
You set up each login one time on the host. Do not log in inside a guest.

| | Codex | Claude Code | Antigravity CLI (`agy`) |
| --- | --- | --- | --- |
| Result | Pass, 2026-12-24 | Pass, 2026-12-30 | Pass, 2026-12-31 |
| Guest | SBX 0.57.0, `codex` agent | SBX 0.57.0, `shell` agent with the `agent-claude` kit | SBX 0.57.0, `codex` agent with the `agent-agy` kit |
| Agent version | 0.180.0 | 2.1.352 | 1.5.28 |
| Host setup | `sbx secret set openai --oauth` | [Claude Code login](#set-up-the-claude-code-login) | `agy login` |
| Login renewal | Automatic | Each year, by hand | Automatic |
| Credential in the guest | Placeholder | Placeholder | Placeholder |
| Host home in the guest | Absent | Absent | Absent |
| Skills loaded | The project skill and Codex built-in skills | The project skill and Claude Code built-in skills | Not checked |
| Personal skills or rules loaded | None | None, with an empty `CLAUDE_CONFIG_DIR` | Not checked |
| Hosts used | `chatgpt.com`, `github.com`, `mcp-gateway.docker.internal` | `api.anthropic.com` is the only permitted host | `daily-cloudcode-pa.googleapis.com`, `www.googleapis.com` |

In the Codex and Claude Code guests, one headless turn read a file from the workspace and used a project skill.
The Claude Code turn was the eval case `mise-writing/split-root-tasks`, which passed all checks.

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

## How the `agy` login works

No setup is necessary if `agy` is signed in on the host. Start it with `sbx env run --name NAME --env-arg agent=agy`.

1. The guest has a login file with the text `proxy-managed` as its token, from the [`agent-agy`](../../src/chezmoi/dot_local/share/sbx-kits/agent-agy/spec.yaml) kit.
2. The SBX proxy on the host puts the real access token in requests to the two hosts in the table.
3. At most every 5 minutes, SBX runs the command in [`~/.sbxenv.yaml`](../../src/chezmoi/dot_sbxenv.yaml) on the host. `agy models` renews an expired login, and the command then reads only the access token. The refresh token stays on the host.

On 2026-12-31, an open session continued after its first token expired.

## Limits

- **An `agy` guest can use your Google access token, but cannot read it.** SBX cannot limit it to one path of a host. Users report that it has the `cloud-platform` scope. [SBX issue 985](https://github.com/docker/sbx-releases/issues/985)
- **SBX has no Google login of its own.** [SBX issue 840](https://github.com/docker/sbx-releases/issues/840) asks for it, and a maintainer expects general OAuth support in Q1 2027. That can replace our kit.
- **SBX adds its own `~/.codex/AGENTS.md` to a Codex guest.** The text is the same in each trial, but it is not part of the case.
- **The built-in `claude` agent of SBX does not accept the Claude login.** The request reaches the API without the token and fails with status 401. The `codex` and `shell` agents pass it on, so [`~/.sbxenv.yaml`](../../src/chezmoi/dot_sbxenv.yaml) adds Claude Code to the `codex` agent. [Upstream report](https://github.com/docker/sbx-releases/issues/601#issuecomment-7324471622)
- **`chezmoi apply` sets up only the Codex login.** `sbx secret set anthropic --oauth` fails for local sandboxes. [SBX issue 997](https://github.com/docker/sbx-releases/issues/997)
- **`agy` eval trials still run on the host.** The boundary is weaker than a guest: `agy` can read host files and loads global skills and rules.
