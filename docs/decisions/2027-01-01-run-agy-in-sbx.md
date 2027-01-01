# Run `agy` in SBX

## Decision

Antigravity CLI (`agy`) runs in SBX with the login of the host: `sbx env run --name NAME --env-arg agent=agy`.
This replaces decision 4 of [Use SBX as the only guest](2026-12-30-sbx-as-the-only-guest.md). Eval trials of `agy` still run on the host.

- **The refresh token stays on the host.** The guest has a placeholder, and the SBX proxy adds the access token. [How it works](../evals/guest-logins.md#how-the-agy-login-works)
- **The token goes to two hosts only**: `daily-cloudcode-pa.googleapis.com` and `www.googleapis.com`. Without the second host, `agy` stops when it reads the user information.
- **Only an `agy` sandbox gets the token.** Codex and Claude Code sandboxes do not contain the `agent-agy` kit.

## Alternatives

- **Docker's `antigravity` kits**: they accept a Gemini API key, which does not use the Antigravity plan, or a new sign-in in each guest, which leaves the real token there. [SBX issue 840](https://github.com/docker/sbx-releases/issues/840)
- **A custom secret from `sbx secret set-custom`**: it worked, but it needs manual setup for each sandbox or gives the token to all sandboxes.

## Revisit

SBX supports a Google login on the host. A maintainer expects this in Q1 2027: [SBX issue 985](https://github.com/docker/sbx-releases/issues/985). Then delete the `agent-agy` login files and the secret command.

Beads: `dotfiles-8sv.36`.
