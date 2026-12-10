---
name: zellij-remote
description: Use for private access to existing Zellij sessions through Tailscale Serve or SSH, including mobile input and connection troubleshooting.
---

# Remote Zellij access

Keep the Zellij web listener on loopback and use Tailscale Serve. Do not use Funnel or a LAN listener.
Serve is private to the tailnet subject to access policy, but certificate transparency logs expose its DNS name.
Check `tailscale serve status` before changing a route.

Zellij web defaults to `127.0.0.1:8082`. The `web_server` option starts the listener; `web_sharing` controls sharing for new sessions and defaults to `off`.
Share only the intended existing session with the share plugin (default shortcut: `Ctrl o`, then `s`).
Start a listener only with authorization.
An interactive token grants terminal access as the host user. Use a read-only token if input is not needed.
Tokens appear once. Keep them out of output, logs, and notes.
Get permission before sending input to a live agent prompt.

For a terminal on a host that already accepts SSH, attach by exact session name:
`ssh -t <user>@<host> 'zellij attach <session>'`.

See [connections and mobile input](../../../docs/zellij-remote.md) for token flags, WSL, mobile keyboards, and cleanup.
