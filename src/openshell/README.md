# OpenShell repository files

Use the runbook to build an image, start a sandbox, and deliver a reviewed commit.
Docker and OpenShell read the files here from the checkout.
Chezmoi applies the separate source tree under `src/chezmoi/`.
Use the installed OpenShell skills for CLI, policy, and troubleshooting guidance. [Runbook](../../docs/openshell-bootstrap.md) · [Local skill](../chezmoi/dot_local/share/agent-plugins/marketplace/exact_plugins/exact_agent-workflows/exact_skills/exact_openshell-sandboxes/SKILL.md)

## Files in this repository

- `../chezmoi/dot_local/bin/executable_openshell-run` installs `~/.local/bin/openshell-run`, the standalone host kickoff CLI for any repository across autonomous Codex (`--mode codex`), human (`--mode interactive`), and HITL (`--provider`, `--sign-session`) workflows. It defaults to `dotfiles-openshell-interactive:bc60774d` (override with `--image`, e.g. `dotfiles-openshell-sandbox:local`), `--cpu 4`, `--memory 4Gi`, `MISE_JOBS=2`, `--mise-lock` endpoint generation, isolated writable `CODEX_HOME=/sandbox/.codex-dispatch`, and non-interactive Codex flags (`-a never --ignore-user-config`). [Runbook kickoff](../../docs/openshell-bootstrap.md#launch-any-repository-with-openshell-run)
- `images/shared/` contains the Dockerfile and guest chezmoi configuration for the shared image, including `/sandbox/.codex-dispatch` as the isolated writable `CODEX_HOME`. [Dockerfile](images/shared/Dockerfile) · [Guest configuration](images/shared/sandbox-chezmoi.toml)
- `policies/` groups policies by repository and agent. The normal dotfiles launch uses the read-only policy.
  Use the push policy only for an explicitly approved guest push.
  The chezmoi-skills pilot and Antigravity CLI use their own policies (`task.yaml` grants `read_write` to `/sandbox/.codex-dispatch` while `/sandbox` remains `read_only`). [Read-only policy](policies/dotfiles/github-read-only.yaml) · [Read-only launch](../../docs/openshell-bootstrap.md#4-start-normal-work-without-github-credentials) · [Push policy](policies/dotfiles/github-push.yaml) · [Pilot policy](policies/chezmoi-skills/task.yaml) · [Antigravity policy](policies/agents/agy.yaml) · [Sandbox policies](https://docs.nvidia.com/openshell/v0.1.9/how-it-works/policies/overview)
- `provider-profiles/` contains the Codex and Antigravity CLI endpoint and credential slot definitions. `codex-dispatch.json` includes both REST endpoints and the `/backend-api/codex/responses` WebSocket endpoint to avoid retry delays. [Codex provider profile](provider-profiles/codex-dispatch.json) · [Antigravity provider profile](provider-profiles/agy-dispatch.json) · [Provider profiles](https://docs.nvidia.com/openshell/v0.1.9/how-it-works/providers/profiles)
- `pilots/chezmoi-skills/` contains the pinned `chezmoi-skills` pilot launcher (`--cpu 4`, `--memory 4Gi`, `dotfiles-openshell-sandbox:8a19efcd`, `/sandbox/.codex-dispatch`, `-a never --ignore-user-config`) and guest setup script (`MISE_JOBS=2`). [Pilot launcher](pilots/chezmoi-skills/run.py) · [Pilot setup](pilots/chezmoi-skills/setup.sh)
- `tools/sidekick.py` starts a scoped guest from a local checkout and returns a verified patch to the host. [Private checkout](../../docs/openshell-bootstrap.md#start-and-collect-a-private-checkout-with-sidekick)
- `tools/github-delivery-profile.py` renders a GitHub profile for one repository.
  The `github-delivery` image stage installs `openshell-delivery` for Git and Beads publication from the guest. [Guest delivery](../../docs/openshell-bootstrap.md#deliver-a-public-repository-task-from-a-guest)
- `tools/` contains the host signer, which supports both single-commit verified signing (`--expected-parent`, `--expected-tree`, `--expected-message-sha256`) and multi-commit `--session` relays (`sign-commit.py --session`). [Signer](tools/sign-commit.py) · [Review and signing](../../docs/openshell-bootstrap.md#6-review-and-sign-a-guest-commit)

Keep project-specific image recipes, setup commands, and network requirements in the project that uses them.
Chezmoi installs the WSL MicroVM Gateway configuration and systemd unit from its source tree.
The host approval catalog controls which OpenShell CLI commands coding agents can run without approval. [Gateway configuration](../chezmoi/dot_config/private_openshell/microvm-gateway.toml.tmpl) · [Systemd unit](../chezmoi/dot_config/systemd/user/openshell-microvm.service.tmpl) · [Host command policy](../chezmoi/.chezmoidata/ai/command_policy/openshell.toml)

## Gateway resources

Use `tools/github-check.py` when a task should fetch a reviewed GitHub commit directly in a disposable guest. [Scoped GitHub checkout](../../docs/openshell-bootstrap.md#run-a-github-check-with-a-scoped-credential)

Track reusable build files, policies, provider profiles, and launch instructions in Git.
Create providers, sandbox templates, and services on the Gateway.
Keep live Gateway state, tokens, and rotating credential values outside Git.

- **Sandbox template.** Store the image, resource limits, and non-secret environment settings on a named Gateway template when tasks reuse them. Select the policy and attach providers when you create each sandbox. [Runbook example](../../docs/openshell-bootstrap.md#optional-templates-and-services) · [Sandbox templates](https://docs.nvidia.com/openshell/v0.1.9/how-it-works/sandboxes/templates)
- **Service.** Expose a loopback port on a running sandbox when its workload needs a Gateway URL. [Runbook example](../../docs/openshell-bootstrap.md#optional-templates-and-services) · [Sandbox services](https://docs.nvidia.com/openshell/v0.1.9/how-it-works/sandboxes/overview#expose-long-running-services)
- **Provider.** Use the provider profile to create a provider on the Gateway with its runtime credentials. [Codex provider profile](provider-profiles/codex-dispatch.json)
