---
name: openshell-sandboxes
description: Start, inspect, or troubleshoot NVIDIA OpenShell sandboxes, or refresh guest skills.
---

# OpenShell sandboxes

Run `openshell` on the host under the central command policy. Run repository tools inside the guest.
Keep host worktrees, primary private keys, `~/.config/github-apps/*.pem`, agent sockets, and raw host tokens outside every guest.

To start a sandbox, run `openshell sb create --template <name> --policy <policy>` (or `--from <image-tag>` when no template exists; `OPENSHELL_SANDBOX_POLICY` supplies a default policy when `--policy` is omitted).
Default to a separate writable guest clone and read-only Git remote access (anonymous for public repositories).

- Read [launch and templates](references/launch-and-templates.md) for Gateway templates, interactive shells, non-interactive Codex or AGY dispatch, disposable probes, and teardown or pruning.
- Read [GitHub App delivery](references/github-app-delivery.md) before attaching GitHub App credentials or enabling push or PR routes.
- Read [refresh skills](references/refresh-skills.md) before uploading draft skills to a running guest or rebuilding the shared image.
- See the [OpenShell runbook](https://github.com/mkobit/dotfiles/blob/main/docs/openshell-bootstrap.md) and [sandbox isolation design](https://github.com/mkobit/dotfiles/blob/main/docs/designs/sandbox-isolation.md) for host setup and shared isolation boundaries.
