# OpenShell files

OpenShell runs Claude Code in a disposable guest. See [Use a guest for local agent work](../../docs/decisions/2026-12-29-guests-for-local-agent-work.md) for the reason, and the [runbook](../../docs/openshell-bootstrap.md) for the commands.
Docker and OpenShell read these files from the checkout. Chezmoi does not deploy them.

- `images/shared/`: the guest image and its chezmoi configuration.
- `guest-setup.sh`: clones this repository and installs its tools in a guest. `mise run openshell:guest-check BRANCH` tests it.
- `policies/agents/claude.yaml`: the policy for Claude Code.
- `policies/evals/check-command.yaml`: the policy for eval checks that run a command in a guest.
- `provider-profiles/`: one file for each access layer. Attach only the layers that the task needs.
  - `claude-dispatch.json`: Claude Code model access.
  - `github-dotfiles.json`: branches and pull requests for this repository, with no merge route.
  - `github-releases.json` and `python-packages.json`: read-only downloads.

Keep Gateway state, tokens, and credential values outside Git.
