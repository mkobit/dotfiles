# Connections and mobile input

## Web tokens and routes

Use the share plugin or `zellij web --create-token` to create a token.
Zellij 0.46 rejects `--create-token` with `--token-name`. Check `zellij web --help` for the installed version.
Use `tailscale serve --bg 8082` for the default listener port and connect to the HTTPS URL from its output.

Stop sharing the intended session or revoke its token to end access.
Remove only the approved Serve route.
`zellij web --stop` stops the server for all web clients. None of these actions requires killing the session.

## Connection and input limits

When Tailscale runs on Windows and Zellij runs in WSL, check that Windows can reach the WSL loopback listener before running Serve on Windows. WSL localhost forwarding depends on its networking configuration.
For Android name resolution, check MagicDNS and split DNS separately from access policy. Do not disable Private DNS before identifying a DNS conflict.

The web client's `xterm.js` input can prevent Gboard swipe typing and dictation. Dictate in another app and paste into the browser.
For Termux over SSH, swipe across the extra keys row to open its native Text Input View.

- [Zellij web client](https://zellij.dev/documentation/web-client.html)
- [Tailscale Serve](https://tailscale.com/docs/reference/tailscale-cli/serve)
- [Tailscale Funnel](https://tailscale.com/docs/reference/tailscale-cli/funnel)
- [WSL networking](https://learn.microsoft.com/windows/wsl/networking)
- [Zellij Android input issue](https://github.com/zellij-org/zellij/issues/4423)
