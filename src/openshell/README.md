# OpenShell repository files

Use the runbook to build an image, start a sandbox, and deliver a reviewed commit.
See the [sandbox isolation design](../../docs/designs/sandbox-isolation.md) for shared OpenShell and SBX requirements, empirical probes, boundaries, and inventories.
Docker and OpenShell read the files here from the checkout.
Chezmoi applies the separate source tree under `src/chezmoi/`.
Use the installed OpenShell skills for CLI, policy, and troubleshooting guidance. [Runbook](../../docs/openshell-bootstrap.md) · [Local skill](../chezmoi/dot_local/share/dotfiles-ai/exact_authored/exact_dotfiles/exact_agent-workflows/exact_skills/exact_openshell-sandboxes/SKILL.md)

## Files in this repository

- `images/shared/` contains the Dockerfile and guest chezmoi configuration for the shared image, including `/sandbox/.codex-dispatch` as the isolated writable `CODEX_HOME`. [Dockerfile](images/shared/Dockerfile) · [Guest configuration](images/shared/sandbox-chezmoi.toml)
- `policies/` groups policies by repository and agent. The normal dotfiles launch uses the read-only policy.
  Use the push policy only for an explicitly approved guest push.
  The chezmoi-skills pilot, Antigravity CLI, and Claude Code use their own policies (`task.yaml` grants `read_write` to `/sandbox/.codex-dispatch` while `/sandbox` remains `read_only`). [Read-only policy](policies/dotfiles/github-read-only.yaml) · [Read-only launch](../../docs/openshell-bootstrap.md#4-start-normal-work-without-github-credentials) · [Push policy](policies/dotfiles/github-push.yaml) · [Pilot policy](policies/chezmoi-skills/task.yaml) · [Antigravity policy](policies/agents/agy.yaml) · [Claude Code policy](policies/agents/claude.yaml) · [Sandbox policies](https://docs.nvidia.com/openshell/v0.1.9/how-it-works/policies/overview)
- `provider-profiles/` contains the Codex, Antigravity CLI, and Claude Code endpoint and credential slot definitions. `codex-dispatch.json` includes both REST endpoints and the `/backend-api/codex/responses` WebSocket endpoint to avoid retry delays. [Codex provider profile](provider-profiles/codex-dispatch.json) · [Antigravity provider profile](provider-profiles/agy-dispatch.json) · [Claude Code provider profile](provider-profiles/claude-dispatch.json) · [Provider profiles](https://docs.nvidia.com/openshell/v0.1.9/how-it-works/providers/profiles)
- `provider-profiles/` also has one profile for each access layer that a task can add: `github-dotfiles.json` (branch and pull request delivery, no merge route), `github-releases.json`, and `python-packages.json`. Attach only the layers that the task needs. [Start command](../../docs/openshell-bootstrap.md#start-claude-code-for-a-task)
- Legacy OpenShell scripts—host commit-signing relays (`sign-commit.py`), task checkpoints (`task-checkpoint.py`), guest GitHub delivery wrappers (`github-delivery-profile.py`, `delivery.py`, `github-askpass`), ad-hoc snapshot/checkout wrappers (`sidekick.py`, `github-check.py`), `chezmoi-skills` pilot launchers (`pilots/chezmoi-skills/run.py`, `setup.sh`), and helper wrappers (`openshell-doctor`, `openshell-enroll-github-app`, `agy-openshell-auth-init`)—were retired and removed in favor of native OpenShell/SBX commands and GitHub App API workflows (`mkobit-agent-dev`). [GitHub App design](../../docs/designs/sandbox-github-app.md)
- `guest-setup.sh` clones this repository and installs its tools in a guest. `mise run openshell:guest-check BRANCH` tests it. [Guest setup](guest-setup.sh)

Keep project-specific image recipes, setup commands, and network requirements in the project that uses them.
Chezmoi installs the WSL MicroVM Gateway configuration and systemd unit from its source tree.
The host approval catalog controls which OpenShell CLI commands coding agents can run without approval. [Gateway configuration](../chezmoi/dot_config/private_openshell/microvm-gateway.toml.tmpl) · [Systemd unit](../chezmoi/dot_config/systemd/user/openshell-microvm.service.tmpl) · [Host command policy](../chezmoi/.chezmoidata/ai/command_policy/openshell.toml)

## Gateway resources

Track reusable build files, policies, provider profiles, and launch instructions in Git.
Create providers, sandbox templates, and services on the Gateway.
Keep live Gateway state, tokens, and rotating credential values outside Git.

- **Sandbox template.** Store the image, resource limits, and non-secret environment settings on a named Gateway template (`openshell sandbox template create -g openshell-microvm <name> --image <tag> --cpu 4 --memory 4Gi --env MISE_JOBS=2 --env CODEX_HOME=/sandbox/.codex-dispatch`) to share defaults without wrapper scripts. Select the policy and attach providers when you create each sandbox. [Runbook example](../../docs/openshell-bootstrap.md#optional-templates-and-services) · [Sandbox templates](https://docs.nvidia.com/openshell/v0.1.9/how-it-works/sandboxes/templates)
- **Service.** Expose a loopback port on a running sandbox when its workload needs a Gateway URL. [Runbook example](../../docs/openshell-bootstrap.md#optional-templates-and-services) · [Sandbox services](https://docs.nvidia.com/openshell/v0.1.9/how-it-works/sandboxes/overview#expose-long-running-services)
- **Provider.** Use the provider profile to create a provider on the Gateway with its runtime credentials. [Codex provider profile](provider-profiles/codex-dispatch.json)
