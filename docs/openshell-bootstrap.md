# OpenShell host bootstrap and sandbox workflow

This guide covers OpenShell 0.1.12 on WSL 2, public repository work, and guest commit signing with a host-held key.
Use anonymous GitHub access in the guest and publish from the host after verification.

## 1. Enable and install OpenShell

OpenShell installs only when `[data.local.bin.openshell].installation_method` is `"github_releases"` in the active `chezmoi` configuration.
The base init template enables the MicroVM Gateway only on Linux x86-64 WSL 2 when `wslpath` is available.
An overlay replaces the base init template, so it must declare the installation method and `microvm = true` itself to enable these targets.
The OpenShell CLI supports other platforms, but this managed MicroVM service uses Linux x86-64 binaries.

Run `chezmoi init` to select the OpenShell installation method.

```bash
chezmoi init
chezmoi diff ~/.local/bin/openshell ~/.local/bin/openshell-doctor \
  ~/.local/bin/openshell-gateway ~/.local/bin/openshell-driver-vm \
  ~/.config/openshell/microvm-gateway.toml ~/.config/systemd
chezmoi apply ~/.local/bin/openshell ~/.local/bin/openshell-doctor \
  ~/.local/bin/openshell-gateway ~/.local/bin/openshell-driver-vm \
  ~/.config/openshell/microvm-gateway.toml ~/.config/systemd
```

The MicroVM Gateway needs `/dev/kvm`, `mke2fs`, `debugfs`, and `e2fsck`, plus a reachable Docker engine for local image export.
The managed service listens on `127.0.0.1:17671` and stores Gateway state and TLS certificates under `~/.local/state/openshell-microvm/`.

```bash
systemctl --user daemon-reload
systemctl --user enable --now openshell-microvm.service
OPENSHELL_LOCAL_TLS_DIR=~/.local/state/openshell-microvm/tls \
  openshell gateway add https://127.0.0.1:17671 --local --name openshell-microvm
openshell status -g openshell-microvm
openshell-doctor
```

Pass `-g openshell-microvm` to Gateway-specific commands when more than one Gateway is registered.
Checkpoint active tasks before you stop the service. Review adjacent `gateway.d` configuration files, which the gateway now loads automatically.
Install matching gateway and VM driver binaries. Restart the service and start a fresh guest to verify the embedded supervisor. [OpenShell 0.1.12 release](https://github.com/ai-openshell/openshell/releases/tag/v0.1.12)

Regenerate saved sandbox SSH configuration when you upgrade from a CLI release earlier than 0.1.11. [OpenShell 0.1.11 release](https://github.com/ai-openshell/openshell/releases/tag/v0.1.11)

```bash
systemctl --user restart openshell-microvm.service
journalctl --user -u openshell-microvm.service
```

### Enroll a GitHub App key

Register a private GitHub App and install it on the repositories that need guest write access.
Grant Contents write, Pull requests write, and Checks read.
Find the client ID in the App settings and the installation ID at the end of the installation settings URL.
Generate a private key for the App. [GitHub App settings](https://github.com/settings/apps) · [Install your App](https://docs.github.com/en/apps/using-github-apps/installing-your-own-github-app)

On the WSL MicroVM host, run `chezmoi init` in a terminal and opt in to GitHub App setup.
Enter the client ID, installation ID, and the absolute path to the key file.
The default key path is `~/.config/openshell/github-app.pem`.
Keep the key file readable only by your user.
Chezmoi remembers the opt-in answer and the identifiers on later init runs.
Keep the PEM in a private local file or export it from your password manager for enrollment.
The managed `~/.config/openshell/github-app.json` contains only setup metadata.

```bash
chezmoi diff ~/.config/openshell/microvm-gateway.toml
chezmoi apply ~/.config/openshell ~/.local/bin/openshell-enroll-github-app
systemctl --user restart openshell-microvm.service
openshell-enroll-github-app
```

The enrollment command stores `github-app-key` in the Gateway's `default` workspace.
It limits use of the key to the GitHub token endpoint for that installation.
Use `--key-file /path/to/key.pem` to enroll from a different private file.
Use `--rotate` to replace the key for the same installation.
Each repository writer references the shared key with `--material-secret private_key=github-app-key`.
An ordinary `chezmoi apply` only manages the configuration.

An overlay inherits the disabled default when it leaves out `data.openshell.github_app`.
An overlay that needs GitHub App enrollment supplies the settings in its own init template.
Keep the private key outside the source tree. [OpenShell workspace secrets](https://docs.nvidia.com/openshell/v0.1.10/how-it-works/providers/overview#shared-secret-material)

## 2. Run the stock guest smoke test

Use the default Ubuntu guest and policy first, with no providers and no host mounts.
This checks Gateway mutual TLS, VM startup, guest command execution, and basic isolation.

```bash
openshell sandbox create -g openshell-microvm --name microvm-smoke \
  --no-keep --no-tty --no-auto-providers -- id
```

Confirm that `id` shows a non-root user and that the command exits with status `0`.
The `--no-keep` option removes the smoke sandbox after completion.

## 3. Build the sandbox image from tracked files

Check out the reviewed commit in a worktree and run this command from the repository root.
Git sends only tracked files to the builder.
The Dockerfile pins the Debian base and the Dockerfile frontend by SHA-256.
It verifies the pinned chezmoi release with a checksum for each supported architecture.
APT selects Debian package versions at build time, and some chezmoi externals can also change between builds.
Review base image updates in Dependabot pull requests.
Update the frontend pin separately. [Docker build practices](https://docs.docker.com/build/building/best-practices/)

```bash
image="dotfiles-openshell-sandbox:local" # Or "dotfiles-openshell-interactive:$(git rev-parse --short HEAD)"
git archive --format=tar HEAD | docker build --platform linux/amd64 \
  -f src/openshell/images/shared/Dockerfile \
  -t "$image" -
```

The [OpenShell image workflow](../.github/workflows/openshell-image.yml) builds the shared `linux/amd64` image from tracked files when its inputs change.
It runs Git, Antigravity, Codex, and Claude as UID 1000 with networking disabled, and checks that `/sandbox` is writable and Git uses SSH signing format.
The CI lint job runs Docker's build checks on the shared Dockerfile.
Run the same check on a reviewed commit with the tracked build context. [Docker build checks](https://docs.docker.com/build/checks/)

```bash
git archive --format=tar HEAD | docker build --check --platform linux/amd64 \
  -f src/openshell/images/shared/Dockerfile -
```

The image provides `/usr/bin/git` and the `/sandbox` environment, including `/sandbox/.codex-dispatch` (mode `0700`, owned by UID/GID `1000`) as the isolated writable `CODEX_HOME` for disposable Codex runs.
Tag local builds as `dotfiles-openshell-sandbox:local` or by commit short SHA as `dotfiles-openshell-interactive:<sha>` (for example, `dotfiles-openshell-interactive:bc60774d`, the default `--image` in `openshell-run`), and pass `--image <tag>` when launching another build.
Use an immutable registry digest when you reference a published image.
Compose that layer into a repository sandbox image when you need the repository's tools.

```dockerfile
FROM <repo-base-image>
COPY --from=dotfiles-openshell-sandbox:local /sandbox /sandbox
ENV HOME=/sandbox \
    PATH="/sandbox/.local/bin:/sandbox/.local/bin/dotfiles:${PATH}" \
    AGY_CLI_DISABLE_AUTO_UPDATE=true \
    GIT_CONFIG_GLOBAL=/sandbox/.config/ai-policy/git/sandbox.gitconfig
WORKDIR /sandbox/workspace
```

### Run a GitHub check with a scoped credential

Use the home machine's local Gateway and create one disposable guest for each task.
Choose an image that contains Git, a shell, and the project's tools.
Reuse an image between tasks that need the same tools.
The guest runs the checkout and project command.

On the host, load a short-lived, fine-grained GitHub PAT as `OPENSHELL_GITHUB_READ_TOKEN`.
Select the one repository and grant read access to its contents when you create the token.
Use a secret manager or a non-echoing shell input to load it.
The helper checks access to the requested repo.
GitHub token settings control which repos the PAT can access.
[Fine-grained PATs](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/managing-your-personal-access-tokens)

```bash
python3 src/openshell/tools/github-check.py \
  --repo "$repository" --commit "$reviewed_commit" --image "$image_tag" \
  -- command argument
```

Set `repository` to `owner/repo` and use the full reviewed commit ID.
For a public smoke check, add `--public` to use anonymous Git.
The helper gives the temporary provider only the selected repository's Git read endpoints.
OpenShell gives the guest a credential placeholder and resolves it for permitted requests.
The helper verifies the commit before it runs the command from the guest checkout and removes its temporary resources when the command ends.
[OpenShell provider credentials](https://docs.nvidia.com/openshell/v0.1.9/how-it-works/providers/overview)

GitHub HTTPS access and SSH commit signing are separate.
Use the existing host signer when a guest change needs a signature for delivery.
The SSH signing key stays on the host.
This helper runs a check with read access.
For full repository tasks, use [`openshell-run`](#launch-any-repository-with-openshell-run) or launch native Codex or AGY in the guest with one prompt/task declaration naming the repository, reviewed base SHA, Bead, required checks, and authorized delivery actions.
The guest checks out the repository, claims and performs the task, runs checks, and completes only the authorized delivery lifecycle. Keep its native session resumable across waits and interruptions.
The host launches the session, signs the reviewed guest commit, and makes approval decisions. See the [rollout plan](designs/openshell-setup.md#1-run-repository-tasks-in-the-guest).

## 4. Start normal work without GitHub credentials

For normal work on any public repository, use `openshell-run` on the host to clone a reviewed commit over anonymous HTTPS into an isolated guest with a read-only Git policy.
Use the manual `openshell sandbox create` flow below when you want to keep a sandbox alive after the command finishes for host bundle review in [section 6](#6-review-and-sign-a-guest-commit).

### Launch any repository with openshell-run

`~/.local/bin/openshell-run` (installed by `chezmoi apply ~/.local/bin/openshell-run` and approval-gated under the host command policy) is the standalone host kickoff CLI for any GitHub repository (`OWNER/REPO`) at a full 40-character lowercase commit SHA.
It supports three workflows:

- **Autonomous Codex (`--mode codex`, default)**: Reads host ChatGPT credentials from `CODEX_HOME/auth.json` (or `~/.codex/auth.json`), creates a temporary copy of [the Codex provider profile](../src/openshell/provider-profiles/codex-dispatch.json) (which allows both REST endpoints and the `wss://chatgpt.com/backend-api/codex/responses` WebSocket endpoint to avoid retry delays), passes `CODEX_ACCOUNT_ID` via `--env-from`, writes disposable auth to the isolated writable `CODEX_HOME=/sandbox/.codex-dispatch`, and runs `codex -a never exec --sandbox danger-full-access --skip-git-repo-check --ephemeral --ignore-user-config --output-last-message /sandbox/.codex-dispatch/last-message -` in `/tmp/project`. Saves `setup.log`, `agent.log`, and `last-message` under `--results-dir` (or a temporary `openshell-run-*` directory).
- **Interactive human session (`--mode interactive`)**: Clones the reviewed commit into `/tmp/project`, runs `mise` setup, and opens `/usr/bin/zsh -il` with writable `MISE_*` directories under `/tmp` and `HISTFILE=/tmp/openshell-zsh-history`.
- **Human-in-the-loop (HITL) and gated delivery**: Attach existing Gateway providers (such as an App-backed writer or AGY provider) with repeatable `--provider <name>`, start background multi-commit host signing with `--sign-session` (`sign-commit.py --session`), and review logs in `--results-dir`. Because `openshell-run` deletes its temporary sandbox, profile, and provider on exit, pair `--sign-session` with an authorized writer `--provider` (or export artifacts during an interactive session), or use the manual sandbox workflow when keeping the sandbox open for host bundle review.

Key options and defaults:

- `--image <tag>`: Defaults to `dotfiles-openshell-interactive:bc60774d`. Pass `--image dotfiles-openshell-sandbox:local` or `--image "dotfiles-openshell-interactive:$(git rev-parse --short HEAD)"` to use a newer local build.
- `--cpu <limit>` / `--memory <limit>`: Default to `4` and `4Gi`. Guest setup sets `MISE_JOBS="${MISE_JOBS:-2}"` to bound concurrent `mise` downloads and builds inside the microVM.
- `--mise-lock <path>`: Parses a local `.mise/mise.lock` or `mise.lock` to generate least-privilege `project_packages` rules for pinned `github.com` release downloads, `api.github.com` release paths, extra HTTPS hosts, and `bun`/`node`/`pnpm` binaries under `/tmp/project-mise/installs/...` alongside `mise.jdx.dev`, `release-assets.githubusercontent.com`, and `registry.npmjs.org`.
- `--sign-session`: Validates host Git `user.name`, `user.email`, and a passphrase-free SSH `user.signingkey`, then runs `src/openshell/tools/sign-commit.py --session` against `/tmp/project` (writing `signer.log` in the results directory).
- `--prompt <text>` / `--prompt-file <path>`: Supply custom instructions in `codex` mode.
- `--gateway <name>`: Defaults to `openshell-microvm`.

```bash
# Autonomous Codex run with pinned mise lockfile endpoints
openshell-run --repo mkobit/dotfiles --commit "$REVIEWED_COMMIT" \
  --mise-lock .mise/mise.lock \
  --prompt "Run project checks and summarize any failures."

# Interactive human terminal with an explicit local image tag
openshell-run --mode interactive --repo mkobit/dotfiles --commit "$REVIEWED_COMMIT" \
  --image dotfiles-openshell-sandbox:local --mise-lock .mise/mise.lock

# HITL run with session commit signing and an attached provider
openshell-run --mode interactive --repo mkobit/chezmoi-skills --commit "$REVIEWED_COMMIT" \
  --mise-lock /path/to/mise.lock --provider chezmoi-skills-writer --sign-session \
  --results-dir /tmp/openshell-results
```

### Start a manual task sandbox for host bundle review

When you want to keep the sandbox alive after execution so you can extract bundles and run single-commit verification on the host, create the sandbox manually.
Set `REVIEWED_REF` to the public branch or tag that contains the reviewed commit.
Set `REVIEWED_COMMIT` to its full 40-character commit ID.
Enter the Beads issue ID if the task has one.

The tracked policy permits Git ref discovery and fetch over HTTPS for `mkobit/dotfiles`. [Read-only policy](../src/openshell/policies/dotfiles/github-read-only.yaml)

```bash
read -r -p 'Reviewed public ref: ' REVIEWED_REF
read -r -p 'Reviewed full commit ID: ' REVIEWED_COMMIT
read -r -p 'Beads issue ID: ' task_bead
[[ "$REVIEWED_COMMIT" =~ ^[0-9a-f]{40}$ ]] || {
  printf 'Enter a full 40-character lowercase commit ID.\n' >&2
  exit 2
}
image="dotfiles-openshell-interactive:bc60774d" # Or dotfiles-openshell-sandbox:local
task_sandbox="task-$(python3 -c 'import uuid; print(uuid.uuid4().hex[:12])')" || exit 1
task_labels=(--label repo=dotfiles)
if [ -n "$task_bead" ]; then
  task_labels+=(--label "bead=$task_bead")
fi
openshell sandbox create -g openshell-microvm --name "$task_sandbox" \
  "${task_labels[@]}" \
  --from "$image" --cpu 4 --memory 4Gi \
  --policy src/openshell/policies/dotfiles/github-read-only.yaml \
  --detach --no-auto-providers -- sleep 3600 || exit 1
if ! openshell sandbox exec -g openshell-microvm "$task_sandbox" -- sh -ec '
  git clone --no-checkout https://github.com/mkobit/dotfiles.git /tmp/dotfiles
  git -C /tmp/dotfiles fetch --no-tags origin "$1"
  git -C /tmp/dotfiles checkout --detach "$2"
  test "$(git -C /tmp/dotfiles rev-parse HEAD)" = "$2"
' sh "$REVIEWED_REF" "$REVIEWED_COMMIT"; then
  printf 'Checkout failed in %s. Inspect the sandbox before starting work.\n' "$task_sandbox" >&2
  exit 1
fi
```

This path does not use GitHub authentication.
Use a separate approved model provider if the coding agent needs model access.
The repository clone lives in writable `/tmp`.

For a Beads task, use the project's tracker instructions on the host.
Use `bd ready` and `bd show "$task_bead"` to select and review one approved issue.
Set `task_actor` to a unique name for this run.
Claim it with `bd --actor "$task_actor" update "$task_bead" --claim` and confirm the assignee before launch.
If the tracker uses claim leases, renew your claim with `bd --actor "$task_actor" heartbeat "$task_bead"` during work.
Pass the issue text and reviewed base to the guest.
Keep the tracker and its credentials on the host, and record the draft PR on the issue after verification. [Beads pilot](https://github.com/mkobit/chezmoi-skills/pull/143)

For a different repository, select its image and read-only policy before launch.
Use its clone URL and guest checkout path in the transfer and signing commands.
Verify its GitHub repository and target branch on the host before publication.

### Start and collect a private checkout with Sidekick

Use the host's local clone and review a full commit ID and the paths needed for the task.
From the dotfiles checkout, run Sidekick with an existing local image that provides Git, Bash, coreutils, and the tools for the project.
Use a dedicated local image with dependencies already installed if the project check needs them.

```bash
python3 src/openshell/tools/sidekick.py start \
  --repo /path/to/local-clone --commit "$reviewed_commit" --image "$image_tag" \
  -- README.md path/to/test-directory
```

Sidekick sends a new Git snapshot of the selected tracked files.
The guest receives no original Git history, host mounts, or credential providers.
The sandbox policy denies network access.
Select regular files or executable files.
Leave symlinks and submodules outside the selected paths.
Keep real data outside the selected paths when the task can use fixtures.

Use the printed connect command and work in `/tmp/sidekick-work`.
Run the project check there.
Commit the changes you want the host to review as one commit on top of the snapshot.
Leave the guest checkout clean before collection.

```bash
python3 src/openshell/tools/sidekick.py collect "$session"
```

Use the session ID printed by `start`.
Sidekick checks the result's base and changed paths, writes the bundle and patch to the private host session directory, and displays the patch.
The default session directory is under `$XDG_STATE_HOME/openshell-sidekick` or `~/.local/state/openshell-sidekick`.
Sidekick deletes the guest after it saves the verified result.
If collection fails, fix the guest result and try again.
Review the patch on the host before applying it to the original checkout.

### Update dependencies in a private repository

Use a source-only snapshot when the guest has no GitHub credentials.
Build the project's tools image on the home machine and omit private data from the snapshot.
If dependency resolution needs network access, use native OpenShell commands with the project's package registry policy.
Use the repository's release age settings and run its checks in the guest.
Keep the reviewed base commit ID with the lockfile diff and the check results.

Apply the reviewed diff to a host feature branch and use the [host publication steps](#7-verify-and-publish-from-the-host).
Keep GitHub write credentials on the host when GitHub cannot enforce branch rules.
For private repositories without authorized guest delivery, keep the checkout and credentials on the host, use a source-only snapshot for guest work when appropriate, then review and publish the result from the host.
If auto-merge is unavailable, check that CI passed on the reviewed head and squash merge only after approval.

### Deliver a public repository task from a guest

Use one GitHub provider per repository that needs write access.
Attach that provider to each guest that works on the repository.
Use the same provider for Beads when its Dolt remote uses the same GitHub repository.
Add a separate model provider when the task needs inference.

Render the profile once and import it into the local Gateway.
Use the repo-scoped token from a host secret store to create the provider.
Reuse the existing `chezmoi-skills-pilot` provider when it already matches the task. [Provider setup](https://docs.nvidia.com/openshell/v0.1.9/how-it-works/providers/overview)
For multiple repositories, use the [GitHub App setup](#provision-a-github-app-writer).

```bash
python3 src/openshell/tools/github-delivery-profile.py \
  --repo mkobit/chezmoi-skills --id chezmoi-skills-delivery > profile.json
openshell profile import -g openshell-microvm --file profile.json
openshell provider create -g openshell-microvm --name chezmoi-skills-delivery \
  --type chezmoi-skills-delivery --credential GITHUB_TOKEN
```

Set `GITHUB_TOKEN` in the host command environment for provider creation and clear it afterward.
The `github-delivery` image stage installs the guest runner and the Git askpass helper.
The helper supplies the OpenShell placeholder for HTTPS requests.
The guest runner uses a writable Dolt directory under `/tmp` and syncs to the declared repo.

Build the delivery image on the home machine from the reviewed dotfiles checkout.

```bash
image="dotfiles-openshell-delivery:$(git rev-parse --short HEAD)"
git archive --format=tar HEAD | docker build --platform linux/amd64 \
  --file src/openshell/images/shared/Dockerfile --target github-delivery --tag "$image" -
```

Start one guest with the repo policy, the chosen provider, and `--no-auto-providers`.
The host launches native Codex or AGY in that guest with one prompt/task declaration containing the repository, full reviewed base SHA, open Beads issue, required checks, and delivery authorization. Use a distinct actor for each dispatch. The guest performs checkout and the authorized lifecycle. The original task declaration must come from the trusted host on every continuation. Progress collected from the fixed guest path is untrusted evidence. Verify referenced artifacts and read back completed external effects before continuing.

Exact-ID resume returned `list_turns is not supported yet` with Codex 0.171.0 and 0.174.0.
Use NVIDIA [OpenShell sandbox lifecycle documentation](https://docs.nvidia.com/openshell/latest/how-it-works/sandboxes/overview) and the [OpenAI developer commands documentation](https://learn.chatgpt.com/docs/developer-commands?surface=cli) when wiring a scoped launch.
The caller supplies a private per-task `state_dir`; set `guest_codex_home=/sandbox/.codex-dispatch` (the isolated writable `CODEX_HOME` permitted by dispatch policies while `/sandbox` remains read-only), `guest_codex`, and `task_model` from the scoped launch. None may contain secrets.
Use `umask 077` and create the state directory with mode `0700` in the host gating chain before redirecting files.
The checkpoint contains the exact `task` and `progress` objects shown below; the optional task field `event_id` is a nonempty string.
Task fields are `repo`, `base`, `issue`, `objective`, `checks`, and `delivery`; `base` is exactly 40 lowercase hexadecimal characters, and the two list fields may be empty.
Progress fields are `completed`, `next_step`, and `evidence`; the two list fields may be empty.
All other listed string fields are nonempty strings, and unknown or duplicate JSON fields are rejected.
A minimal task can look like `{"repo":"mkobit/dotfiles","base":"6cf4b58f29e24ff6f4e41e07785e682a58a54b60","issue":"cz-skl-c32","objective":"Complete the authorized repair","checks":[],"delivery":[]}`.
A minimal progress object can look like `{"completed":[],"next_step":"Run the requested checks","evidence":[]}`.
Do not put secrets in either document.

```bash
umask 077
task_guest="$task_sandbox"
trusted_task="$state_dir/trusted-task.json"
progress_file="$state_dir/progress.json"
checkpoint_file="$state_dir/task-checkpoint.json"

if install -d -m 0700 "$state_dir" &&
  openshell -g openshell-microvm sandbox exec --no-tty --no-login-shell \
  "$task_guest" -- cat /tmp/openshell-delivery/progress.json > "$progress_file"; then
  python3 src/openshell/tools/task-checkpoint.py save \
    --task "$trusted_task" --progress "$progress_file" \
    --checkpoint "$checkpoint_file" &&
  python3 src/openshell/tools/task-checkpoint.py prompt \
    --checkpoint "$checkpoint_file" > "$state_dir/fresh-task-prompt.txt" &&
  openshell -g openshell-microvm sandbox exec --no-tty --no-login-shell \
    "$task_guest" -- env CODEX_HOME="$guest_codex_home" "$guest_codex" \
    -a never exec --sandbox danger-full-access --skip-git-repo-check \
    --ephemeral --ignore-user-config -m "$task_model" - \
    < "$state_dir/fresh-task-prompt.txt"
else
  printf 'Progress collection failed; Codex was not launched.\n' >&2
  exit 1
fi
```

The JSON collected from `/tmp/openshell-delivery/progress.json` is guest evidence. An empty `delivery` array authorizes no external writes.
A fresh invocation in the same running guest can use its existing files.
For a replacement guest, use the saved host checkpoint and restore only verified artifacts. Stop when required evidence is missing. Recover a verified artifact or restart the incomplete step after checking its effects.
The host approves each delivery action and signs approved commits.
Future workloads are homelab-gp4 for event-driven and MCP scope, homelab-vta for read-only health and inventory, and homelab-m80.5 for Spotify events and local music import.
An optional `event_id` belongs in the same lifecycle, and this step makes no access changes.
The runner task file carries the repository, base, issue, and checks. Include `merge_pr` only when that exact PR's merge is explicitly authorized.

```json
{
  "repo": "mkobit/chezmoi-skills",
  "base": "4c3b36dcf84463e3d85f55c6c27c600cfc09de2a",
  "issue": "cz-skl-n00",
  "actor": "openshell-n00-example",
  "checks": ["validate"]
}
```

Run `openshell-delivery --task /tmp/task.json checkout` inside the guest.
For chezmoi-skills, use the `PATH` and writable mise directories from the [pilot setup script](../src/openshell/pilots/chezmoi-skills/setup.sh).
Run `mise trust` and `mise install bun github:gastownhall/beads` in `/tmp/openshell-delivery/code`.
Use the executable from `mise which bun` for project checks and the image's `chezmoi` for template checks.
Pass the path from `mise which bd` with the runner's `--bd` option if Beads is outside `PATH`.

Run `openshell-delivery --task /tmp/task.json claim` to claim and sync the issue before editing.
Do the work in `/tmp/openshell-delivery/code` and run the project's checks.
Use the [dedicated signer](#6-review-and-sign-a-guest-commit) for one commit on the declared base.
Use `publish --title TITLE --body-file /tmp/pr.md` with the same task declaration to push the signed branch and open a draft PR.
The runner records the PR in Beads and syncs the update.

Per-PR auto-merge is an opt-in that queues that PR until required checks pass; repository support and settings vary. For an authorized merge through this guest runner, add the exact PR number as `merge_pr` in the task declaration. The ordinary profile has no merge API route; temporarily enable a route for only that PR, then restore the base profile. Do not grant broad merge access.
Render the same profile with `--merge-pr NUMBER` and update it with the exported `--resource-version`.
Include `--github-app` again if the provider uses installation tokens.
Use this temporary profile change only when no other guest uses that provider.
Start a guest with the updated profile or recreate the task guest after publication.
Run `merge --head SHA` with the same task declaration and the exact signed PR head. `delivery.py` verifies that SHA is the PR head on the declared branch and repository, confirms its GitHub signature verification and all declared check runs passed, and sends the same SHA in the squash-merge request. Any changed head requires fresh verification and authorization. The runner then reads back the merge and closes and syncs the issue.
Remove the guest and restore the base profile with its current resource version.
Keep the repo provider for the next task.

#### Provision a GitHub App writer

Install a GitHub App on the repositories that need guest write access.
Grant the app write access to contents and pull requests, and read access to checks.
Set up one writer provider for each repository.
The Gateway mints a short-lived token for the one repository ID and the permissions on that provider.
The guest receives a token placeholder. [OpenShell GitHub App setup](https://docs.nvidia.com/openshell/v0.1.10/how-it-works/providers/profiles#github-app-installation-tokens)

Complete [App key enrollment](#enroll-a-github-app-key) first.
Read the IDs from the local metadata file.
The dispatcher uses the provider name when it starts a guest.

```bash
repo="mkobit/chezmoi-skills"
provider="chezmoi-skills-writer"
app_config=~/.config/openshell/github-app.json
app_client_id=$(jq -er .client_id "$app_config")
app_installation_id=$(jq -er .installation_id "$app_config")
repo_id=$(gh api "repos/$repo" --jq .id)
python3 src/openshell/tools/github-delivery-profile.py \
  --repo "$repo" --id "$provider" --github-app > profile.json
openshell profile import -g openshell-microvm --file profile.json
openshell provider create -g openshell-microvm \
  --name "$provider" --type "$provider" --runtime-credentials
openshell provider refresh configure -g openshell-microvm "$provider" \
  --credential-key GITHUB_TOKEN --strategy github-app-installation \
  --material "client_id=$app_client_id" --material "installation_id=$app_installation_id" \
  --material "repository_ids=[$repo_id]" \
  --material 'permissions={"checks":"read","contents":"write","pull_requests":"write"}' \
  --material-secret private_key=github-app-key
openshell provider refresh rotate -g openshell-microvm "$provider" --credential-key GITHUB_TOKEN
openshell provider refresh status -g openshell-microvm "$provider"
```

After a successful mint, attach the named writer to a guest for the same repository.
For the same GitHub credential slot, attach only one writer to a guest.

#### Check or rotate the writer

Use these commands to inspect the shared secret endpoint, repository policy, and last token refresh.
The commands report metadata and policy.

```bash
openshell secret get -g openshell-microvm github-app-key -o json
openshell profile export -g openshell-microvm chezmoi-skills-writer -o json
openshell provider refresh status -g openshell-microvm chezmoi-skills-writer
```

Check that the App installation includes only approved repositories.
Keep the App key in a password manager or an owner-only file.
Remove extra plaintext copies after you verify secure storage.
The key can mint tokens for the App installation, so protect it even when each writer has a narrower scope.
Keep a writer's merge route disabled until a specific pull request has approval.

To replace the key, generate a new PEM in GitHub and import it with `openshell-enroll-github-app --rotate --key-file /path/to/new.pem`.
Run `openshell provider refresh rotate` for each writer and confirm the refresh succeeds.
Revoke the old key in GitHub after the new key works. [GitHub App key management](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/managing-private-keys-for-github-apps)

#### Pilot evidence

On 2026-12-08, the local Gateway minted a token for `chezmoi-skills-writer` using the shared workspace key.
A disposable guest read GitHub checks and passed a dry-run push to `mkobit/chezmoi-skills`.
The Gateway denied an API request to `mkobit/dotfiles`.
The remote test branch was absent after the dry run, and the guest was removed.
A signed push and pull request with the App-backed writer remain to be tested.
[Gateway upgrade](https://github.com/mkobit/dotfiles/pull/1274) · [Delivery runner](https://github.com/mkobit/dotfiles/pull/1272) · [Writer profiles](https://github.com/mkobit/dotfiles/pull/1275) · [Enrollment](https://github.com/mkobit/dotfiles/pull/1277)

### Provision the Antigravity CLI provider

Use the tracked [Antigravity provider profile](../src/openshell/provider-profiles/agy-dispatch.json) and the [Antigravity sandbox policy](../src/openshell/policies/agents/agy.yaml) to give a disposable guest short-lived Antigravity API access without copying the host refresh token into the guest.
Lint and import the profile, create the provider with `--runtime-credentials`, and configure `oauth2-refresh-token` refresh material on the host Gateway.
Supply `client_id` and `AGY_OAUTH_REFRESH_TOKEN` from your host secret store or a non-echoing shell prompt, and clear `AGY_OAUTH_REFRESH_TOKEN` from the host shell environment after configuration.

```bash
openshell profile lint -g openshell-microvm --file src/openshell/provider-profiles/agy-dispatch.json
openshell profile import -g openshell-microvm --file src/openshell/provider-profiles/agy-dispatch.json
openshell provider create -g openshell-microvm \
  --name agy-dispatch --type agy-dispatch --runtime-credentials
openshell provider refresh configure -g openshell-microvm agy-dispatch \
  --credential-key AGY_AUTH_ACCESS_TOKEN \
  --strategy oauth2-refresh-token \
  --material "client_id=$agy_client_id" \
  --material "token_endpoint_auth_method=none" \
  --secret-material-env refresh_token=AGY_OAUTH_REFRESH_TOKEN
unset AGY_OAUTH_REFRESH_TOKEN
openshell provider refresh rotate -g openshell-microvm agy-dispatch --credential-key AGY_AUTH_ACCESS_TOKEN
openshell provider refresh status -g openshell-microvm agy-dispatch
```

Attach `--provider agy-dispatch` and `--policy src/openshell/policies/agents/agy.yaml` when you create the guest.
Because the guest has no D-Bus keyring, `agy` reads `$HOME/.gemini/antigravity-cli/antigravity-oauth-token`.
The guest startup hook (`agy-openshell-auth-init`, invoked automatically by shell initialization when `AGY_AUTH_ACCESS_TOKEN` starts with `openshell:resolve:env:`) writes that file with mode `0600` containing only the OpenShell credential placeholder and non-secret metadata.
No refresh token or real OAuth secret is written inside the guest; the Gateway substitutes the short-lived bearer token on permitted `www.googleapis.com` and `daily-cloudcode-pa.googleapis.com` requests.

## 5. Run the chezmoi-skills pilot

For a pinned smoke test of `chezmoi-skills` (separate from the general-purpose `openshell-run` CLI), run the pilot launcher from the repository root after you build or load its pinned image `dotfiles-openshell-sandbox:8a19efcd`.
It uses the existing `openshell-microvm` Gateway by default, requests `--cpu 4` and `--memory 4Gi` (overridable with `--cpu` and `--memory`), limits `mise` setup concurrency with `MISE_JOBS=2`, uses `/sandbox/.codex-dispatch` as the isolated writable `CODEX_HOME`, and invokes Codex non-interactively with `-a never exec --sandbox danger-full-access --skip-git-repo-check --ephemeral --ignore-user-config`.
It reads the host Codex ChatGPT login from `CODEX_HOME/auth.json`, or `~/.codex/auth.json` when `CODEX_HOME` is not set.
Use a Codex login that stores credentials in this file.
Set this checkout's `git config user.signingkey` to the path of a readable SSH private key without a passphrase.
The launcher signs as the pilot identity, `Mike Kobit <mkobit@gmail.com>`.

```bash
python3 src/openshell/pilots/chezmoi-skills/run.py
```

Pass `--gateway <name>` to use another registered Gateway, or `--cpu` / `--memory` to override the `4` / `4Gi` defaults.
The launcher uses a per-task copy of the tracked Codex provider profile, which includes both REST endpoints and the `wss://chatgpt.com/backend-api/codex/responses` WebSocket endpoint.
Use `openshell profile lint -g openshell-microvm --file src/openshell/provider-profiles/codex-dispatch.json` to check the profile before import.
Supply the access token on the host when you create a provider. [Codex provider profile](../src/openshell/provider-profiles/codex-dispatch.json)
The task uses a read-only clone of the pinned `chezmoi-skills` revision and creates one empty, signed commit to check host signing.
The launcher creates a private directory under the OS temporary directory and prints its path.
It keeps logs there and adds `result.bundle` only after it verifies the signed commit and removes the temporary Gateway profile, provider, and sandbox.

## 6. Review and sign a guest commit

Use a dedicated Ed25519 key for guest commits.
Keep the private key on the host and set `signing_key` to its absolute path.
Add a line of the form `agent@example.org namespaces="git" ssh-ed25519 <public-key-data>` to the host's Git `gpg.ssh.allowedSignersFile`.
Use `ssh-keygen -y -f "$signing_key"` to get the public key from the actual host private key.
Use that public key in the allowed signers entry and register it as a GitHub **Signing Key**.
Set `allowed_signers` to the absolute path of the host allowed signers file.
[Git SSH signing settings](https://git-scm.com/docs/git-config#Documentation/git-config.txt-gpgsshprogram)

After the guest finishes its work and checks, stage the intended files in `/tmp/dotfiles`.
Create one unsigned candidate commit.
Set `signing_name`, `signing_email`, and `message` to the intended author name, email, and commit message.

```bash
git -C /tmp/dotfiles -c user.name="$signing_name" -c user.email="$signing_email" \
  commit --no-gpg-sign -m "$message"
```

Run the remaining commands on the host in Bash, except for the guest amend.
Use the trusted full `REVIEWED_COMMIT` from step 4.
Stop if a command block fails.
Use `git fetch` with object validation to import the candidate bundle into a private temporary repository.
Check the sole parent against the trusted base, then review the full diff and commit message.

```bash
review="$(mktemp -d)" &&
  git -C "$review" init --bare &&
  openshell sandbox exec -g openshell-microvm --no-tty --no-login-shell "$task_sandbox" -- \
    git -C /tmp/dotfiles bundle create - HEAD > "$review/candidate.bundle" &&
  git -C "$review" bundle verify "$review/candidate.bundle" &&
  git -C "$review" -c fetch.fsckObjects=true fetch "$review/candidate.bundle" HEAD &&
  test "$(git -C "$review" show -s --format=%P FETCH_HEAD)" = "$REVIEWED_COMMIT" &&
  reviewed_tree="$(git -C "$review" rev-parse 'FETCH_HEAD^{tree}')" &&
  git -C "$review" cat-file commit FETCH_HEAD > "$review/candidate.raw" &&
  sed '1,/^$/d' "$review/candidate.raw" > "$review/candidate.message" &&
  reviewed_message="$(sha256sum < "$review/candidate.message")" &&
  git -C "$review" diff --binary --no-color --no-ext-diff --no-textconv \
    --ignore-submodules=none "$REVIEWED_COMMIT" FETCH_HEAD -- > "$review/candidate.patch" &&
  LC_ALL=C sed -n 'l 0' "$review/candidate.message" "$review/candidate.patch"
```

Continue only if the checks pass and you approve the candidate.
The display marks line ends with `$` and escapes nonprintable bytes.
Run the trusted host signer with the reviewed parent, tree, and exact message hash.
Use the same `signing_name` and `signing_email` as in the candidate.

```bash
python3 src/openshell/tools/sign-commit.py \
  --gateway openshell-microvm --sandbox "$task_sandbox" --repo /tmp/dotfiles \
  --key "$signing_key" --identity "$signing_name <$signing_email>" \
  --expected-parent "$REVIEWED_COMMIT" --expected-tree "$reviewed_tree" \
  --expected-message-sha256 "${reviewed_message%% *}"
```

When the signer reports that it is ready, amend the candidate in the guest.

```bash
git -C /tmp/dotfiles commit --amend -S --only --reset-author --no-edit --cleanup=verbatim
```

Check that the signer reports success and exits with status 0.
Each single-commit signer invocation accepts one request and checks the parent, tree, author, committer, and exact message before it releases a signature.
Any process that runs as the sandbox user can submit a request while the relay is active.

### Session-scoped signing (`--session`)

When an interactive or autonomous guest workflow creates multiple commits before host review (or when you pass `--sign-session` to `openshell-run`), start `sign-commit.py` with `--session`:

```bash
python3 src/openshell/tools/sign-commit.py \
  --gateway openshell-microvm --sandbox "$task_sandbox" --repo /tmp/project \
  --key "$signing_key" --identity "$signing_name <$signing_email>" \
  --session --max-commits 10
```

`--session` keeps the guest relay active for up to `--max-commits` commits (default `10`) and raises the default `--timeout` from `120` to `3600` seconds.
Because commits are created dynamically during the session, `--session` cannot be combined with `--expected-parent`, `--expected-tree`, or `--expected-message-sha256`; it still verifies the commit size and authorized `--identity` (`author` and `committer` headers) while keeping the SSH private key on the host.
Keep single-commit mode with `--expected-parent`, `--expected-tree`, and `--expected-message-sha256` when gating one pre-reviewed candidate commit before host publication.

## 7. Verify and publish from the host

Transfer the signed commit into the same host repository.
Check its sole parent, tree, author, committer, and SSH signature.
Compare the signature fingerprint with the fingerprint of the host signing key.
Compare the commit message with the approved message and record the verified commit ID only after all checks pass.

```bash
unset commit_sha
openshell sandbox exec -g openshell-microvm --no-tty --no-login-shell "$task_sandbox" -- \
  git -C /tmp/dotfiles bundle create - HEAD > "$review/signed.bundle" &&
  git -C "$review" bundle verify "$review/signed.bundle" &&
  git -C "$review" -c fetch.fsckObjects=true fetch "$review/signed.bundle" HEAD &&
  test "$(git -C "$review" show -s --format=%P FETCH_HEAD)" = "$REVIEWED_COMMIT" &&
  test "$(git -C "$review" rev-parse 'FETCH_HEAD^{tree}')" = "$reviewed_tree" &&
  git -C "$review" config --local gpg.format ssh &&
  git -C "$review" config --local gpg.ssh.allowedSignersFile "$allowed_signers" &&
  GIT_DIR="$review" git verify-commit FETCH_HEAD &&
  ssh-keygen -y -f "$signing_key" > "$review/signing.pub" &&
  fingerprint="$(ssh-keygen -E sha256 -lf "$review/signing.pub")" &&
  read -r _ signing_fingerprint _ <<< "$fingerprint" &&
  test "$(git -C "$review" show -s --format=%GF FETCH_HEAD)" = "$signing_fingerprint" &&
  identity="$signing_name <$signing_email>" &&
  test "$(git -C "$review" show -s --format='%an <%ae>%n%cn <%ce>' FETCH_HEAD)" = "$identity"$'\n'"$identity" &&
  git -C "$review" cat-file commit FETCH_HEAD > "$review/signed.raw" &&
  sed '1,/^$/d' "$review/signed.raw" > "$review/signed.message" &&
  cmp "$review/candidate.message" "$review/signed.message" &&
  commit_sha="$(git -C "$review" rev-parse FETCH_HEAD)"
```

When publication is authorized, use host Git credentials to push the verified commit ID to the approved feature branch.
Set `feature_ref` to a new full ref under `refs/heads/`.
Check the remote commit ID and GitHub signature before you create a pull request.

```bash
unset published_sha
remote=git@github.com:mkobit/dotfiles.git
test -n "${commit_sha:-}" &&
  test "${feature_ref#refs/heads/}" != "$feature_ref" &&
  test "$feature_ref" != refs/heads/main &&
  git check-ref-format "$feature_ref" &&
  existing_ref="$(git ls-remote --refs "$remote" "$feature_ref")" &&
  test -z "$existing_ref" &&
  git -C "$review" push --force-with-lease="$feature_ref:" "$remote" "$commit_sha:$feature_ref" &&
  test "$(git ls-remote --refs "$remote" "$feature_ref")" = "$commit_sha"$'\t'"$feature_ref" &&
  test "$(gh api "repos/mkobit/dotfiles/commits/${commit_sha}" --jq .commit.verification.verified)" = true &&
  published_sha="$commit_sha"
```

After the remote checks pass, create a draft pull request from the host if authorized.
Set `pr_title` to the title and `pr_body` to the path of the description file.
Check that the draft PR head is the verified commit.

```bash
feature_branch="${feature_ref#refs/heads/}"
test -n "${published_sha:-}" &&
  test "$published_sha" = "$commit_sha" &&
  pr_url="$(gh pr create --repo mkobit/dotfiles --base main --head "$feature_branch" \
    --draft --title "$pr_title" --body-file "$pr_body")" &&
  printf '%s\n' "$pr_url" &&
  test "$(gh pr view "$pr_url" --json headRefOid,isDraft --jq 'select(.isDraft).headRefOid')" = "$commit_sha"
```

## 8. Remove the task sandbox

List the sandboxes for the repository.
Add the bead selector if the task has a Beads issue.
Set `task_sandbox` to the exact name of the sandbox to inspect. [Sandbox labels](https://docs.nvidia.com/openshell/v0.1.9/how-it-works/sandboxes/overview#label-a-sandbox)

```bash
task_selector=repo=dotfiles
if [ -n "${task_bead:-}" ]; then
  task_selector+=",bead=$task_bead"
fi
openshell sandbox list -g openshell-microvm --selector "$task_selector"
openshell sandbox get -g openshell-microvm "$task_sandbox" --output json
```

Delete that sandbox after the task ends and you verify that the reviewed artifact is on the host.
For a failed task, inspect the failure and keep any files or logs you need before you delete the sandbox.
Wait until the task sandbox is absent from `openshell sandbox list -g openshell-microvm`.
The Gateway can accept the delete request before it detaches the provider.
If you created a model provider or profile for this task, set `task_provider` or `task_profile` to its name before cleanup.
Provider deletion removes the Gateway's copy of the credential.
Remove the temporary review directory after you finish using the bundles.

```bash
openshell sandbox delete -g openshell-microvm "$task_sandbox"
openshell sandbox list -g openshell-microvm
```

```bash
if [ -n "${task_provider:-}" ]; then
  openshell provider delete -g openshell-microvm "$task_provider"
fi
if [ -n "${task_profile:-}" ]; then
  openshell profile delete -g openshell-microvm "$task_profile"
fi
if [ -n "${review:-}" ]; then
  rm -r -- "$review"
fi
```

## Optional templates and services

Create a named template if you reuse the same image across tasks. [Sandbox templates](https://docs.nvidia.com/openshell/v0.1.9/how-it-works/sandboxes/templates)

```bash
openshell sandbox template create -g openshell-microvm dotfiles-task \
  --image dotfiles-openshell-sandbox:local # Or dotfiles-openshell-interactive:<sha>
```

In step 4's manual launch, replace `--from "$image"` with `--template dotfiles-task` (or pass `--image dotfiles-openshell-interactive:<sha>` / `--image dotfiles-openshell-sandbox:local` to `openshell-run`).
Keep `--policy` on the sandbox create command.
If a task needs model access, attach its approved provider to that sandbox.
The template can also hold resource limits and non-secret environment settings.
Use a direct launch with `--from` for a task that needs `--env-from`.

Use a named service when a workload already listens on a loopback port inside the sandbox and its Gateway has service routing configured.
Set `task_gateway` to that Gateway's name and `task_sandbox` to the running sandbox name.
This example exposes a process on port 8080 and shows its Gateway URL. [Sandbox services](https://docs.nvidia.com/openshell/v0.1.9/how-it-works/sandboxes/overview#expose-long-running-services)

```bash
openshell service expose -g "$task_gateway" "$task_sandbox" 8080 web
openshell service get -g "$task_gateway" "$task_sandbox" web
```

OpenShell strips incoming `Authorization` headers by default.
Run `openshell service delete -g "$task_gateway" "$task_sandbox" web` when the endpoint is no longer needed.

[OpenShell 0.1.9 GitHub provider and push reference](https://docs.nvidia.com/openshell/v0.1.9/tutorials/github-push-access)
[OpenShell 0.1.9 MicroVM configuration](https://docs.nvidia.com/openshell/v0.1.9/how-it-works/gateways/configuration#microvm)
[OpenShell 0.1.9 provider credential injection](https://docs.nvidia.com/openshell/v0.1.9/how-it-works/providers/overview#how-credential-injection-works)
