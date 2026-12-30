# OpenShell host bootstrap and sandbox workflow

This guide covers OpenShell 0.1.12 on WSL 2, public repository work, and guest commit signing with a host-held key.
To start a task on a host that is already set up, use the next section. The numbered sections are the host setup and the older manual workflow.

## Start Claude Code for a task

These commands start Claude Code in a disposable MicroVM, with the repository cloned in the guest and no host files mounted.
Each provider is one layer:

| Provider | Adds |
| --- | --- |
| `claude-dispatch` | Claude Code model access. This is the only agent layer |
| `github-$task` | Clone, push, and pull requests for `mkobit/dotfiles` only. It has no merge route |
| `github-releases` | Read-only release downloads for `mise` and `uv` |
| `python-packages` | Read-only PyPI downloads |

Do this one time, after [Claude Code provider setup](#provision-the-claude-code-provider):

```sh
export OPENSHELL_GATEWAY=openshell-microvm
for p in github-dotfiles github-releases python-packages; do openshell profile import --file "$HOME/.local/share/chezmoi/src/openshell/provider-profiles/$p.json"; done
for p in github-releases python-packages; do openshell provider create --name "$p" --type "$p"; done
```

After a change to a profile file, update the Gateway copy. The update must contain the current version number of that copy:

```sh
p=python-packages
v=$(openshell profile export "$p" -o json | jq .resource_version)
jq ".resource_version = $v" "$HOME/.local/share/chezmoi/src/openshell/provider-profiles/$p.json" >"/tmp/$p.json" && openshell profile update "$p" --file "/tmp/$p.json"
```

[`guest-setup.sh`](../src/openshell/guest-setup.sh) clones the repository and installs its tools in the guest.
It uses `uv`, Beads, and Python from the image when their versions fit the repository, and downloads them if they do not.
To test a pushed branch in a guest that is removed afterwards, run `mise run openshell:guest-check BRANCH`.
To test an image before you update the template, add `--image IMAGE`.

Set `task` to a short sandbox name and `prompt` to the task, then paste the commands.
The first start with a new image takes about 90 seconds more, because OpenShell builds the disk image.

```sh
export OPENSHELL_GATEWAY=openshell-microvm
GITHUB_TOKEN=$(github-app-mint-token --repo mkobit/dotfiles --profile author) openshell provider create --name "github-$task" --type github-dotfiles --credential GITHUB_TOKEN &&
  openshell sandbox create --name "$task" --template dotfiles-task --policy "$HOME/.local/share/chezmoi/src/openshell/policies/agents/claude.yaml" --no-auto-providers --provider claude-dispatch --provider "github-$task" --provider github-releases --provider python-packages --detach -- sleep infinity &&
  openshell sandbox exec "$task" --no-tty --no-login-shell -- sh -s "claude-openshell-$task" <"$HOME/.local/share/chezmoi/src/openshell/guest-setup.sh" &&
  openshell sandbox exec "$task" --no-tty --no-login-shell -- sh -c '
    . /tmp/home/env; cd /tmp/home/repo
    export CLAUDE_CONFIG_DIR=/tmp/home/.claude; mkdir -p "$CLAUDE_CONFIG_DIR"
    [ -e "$CLAUDE_CONFIG_DIR/.claude.json" ] || echo "{\"projects\":{\"$PWD\":{\"hasTrustDialogAccepted\":true}}}" >"$CLAUDE_CONFIG_DIR/.claude.json"
    exec claude -p "$1" --dangerously-skip-permissions </dev/null' sh "$prompt"
```

`claude -p` prints its answer when it is finished.
To give more work to the same guest, set a new `prompt` and paste only the last `openshell sandbox exec` command.

Put the delivery rule in the prompt:

- For a pull request, tell the worker to push a branch and then to use `gh api repos/mkobit/dotfiles/pulls -f title=TITLE -f head=BRANCH -f base=main -f body=BODY`. `gh pr create` does not work, because it uses GraphQL, which the profile does not allow.
- For a test, tell the worker to use only `git push --dry-run`.
- For a read-only task, use `--profile read` in the first command. GitHub then refuses each push.

A worker cannot merge, because the profile has no merge route. Merge from the host.
The commits are not signed; see [commit signatures](designs/sandbox-github-app.md#commit-signatures).
The worker has its own Beads actor, `claude-openshell-$task`. Tell it if it may change Beads. If it may, tell it to close or unclaim its issue and to run `bd dolt push` at the end.

After each run, also after a run that failed, release the Beads claims that the worker still holds:

```sh
openshell sandbox exec "$task" --no-tty --no-login-shell -- sh -c '. /tmp/home/env; cd /tmp/home/repo; ids=$(bd list --assignee "$BEADS_ACTOR" --status in_progress --limit 0 --json | jq -r ".[].id"); [ -z "$ids" ] || { bd unclaim $ids && bd dolt pull && bd dolt push; }'
```

The GitHub token expires after one hour. To renew it for a longer task:

```sh
GITHUB_TOKEN=$(github-app-mint-token --repo mkobit/dotfiles --profile author) openshell provider update "github-$task" --credential GITHUB_TOKEN
```

Make sure that the work you need is pushed, then remove the guest and its token:

```sh
openshell sandbox delete "$task"; openshell provider delete "github-$task"
```

To use a different agent, change `claude-dispatch` to that agent's provider, and change the last `sandbox exec` command.

## 1. Enable and install OpenShell

OpenShell installs only when `[data.local.bin.openshell].installation_method` is `"github_releases"` in the active `chezmoi` configuration.
The base init template enables the MicroVM Gateway only on Linux x86-64 WSL 2 when `wslpath` is available.
An overlay replaces the base init template, so it must declare the installation method and `microvm = true` itself to enable these targets.
The OpenShell CLI supports other platforms, but this managed MicroVM service uses Linux x86-64 binaries.

Run `chezmoi init` to select the OpenShell installation method.

```bash
chezmoi init
chezmoi diff ~/.local/bin/openshell \
  ~/.local/bin/openshell-gateway ~/.local/bin/openshell-driver-vm \
  ~/.config/openshell/microvm-gateway.toml ~/.config/systemd
chezmoi apply ~/.local/bin/openshell \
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
openshell doctor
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
The default key path is `~/.config/github-apps/mkobit-agent-dev.pem`.
Keep the key file readable only by your user.
Chezmoi remembers the opt-in answer and the identifiers on later init runs.
Keep the PEM in a private local file or export it from your password manager for enrollment.
The managed `~/.config/github-apps/mkobit-agent-dev.json` contains only setup metadata.

```bash
chezmoi diff ~/.config/openshell/microvm-gateway.toml ~/.config/github-apps/mkobit-agent-dev.json
chezmoi apply ~/.config/openshell ~/.config/github-apps
systemctl --user restart openshell-microvm.service
```

The legacy `openshell-enroll-github-app` wrapper was retired and removed.
Use native `openshell secret` commands on the host to enroll or rotate `github-app-key` in the Gateway's `default` workspace, restricted to `https://api.github.com/app/installations/<installation_id>/access_tokens`.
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
The image requests Python 3.14. The uv release in the mise lockfile selects the patch version.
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
The CI image job runs Docker's build checks and requires the Rego image policy.
The policy requires digest pins and limits external images to AWS Public ECR.
To run the same checks on a local commit, use `mise run openshell:check`.
[Docker build checks](https://docs.docker.com/build/checks/)

The image provides `/usr/bin/git` and the `/sandbox` environment, including `/sandbox/.codex-dispatch` (mode `0700`, owned by UID/GID `1000`) as the isolated writable `CODEX_HOME` for disposable Codex runs.
Tag local builds as `dotfiles-openshell-sandbox:local` or by commit short SHA as `dotfiles-openshell-interactive:<sha>` (for example, `dotfiles-openshell-interactive:bc60774d`), and pass `--from <tag>` to `openshell sandbox create` or `--image <tag>` to `openshell sandbox template create`.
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

### Rebuild the image automatically with chezmoi

On a WSL MicroVM host (outside CI), `chezmoi apply` runs the `run_onchange_` script ([`run_onchange_after_openshell_image.sh.tmpl`](../src/chezmoi/run_onchange_after_openshell_image.sh.tmpl)) automatically whenever `src/openshell/images/shared/Dockerfile` or `src/openshell/images/shared/sandbox-chezmoi.toml` changes.
It rebuilds `dotfiles-openshell-sandbox:<short-sha>` and `dotfiles-openshell-sandbox:local` from tracked files, reuses BuildKit layers and the `openshell-chezmoi` cache mount for fast incremental rebuilds, and refreshes the `dotfiles-task` Gateway template.
The rebuild requires `docker` and `openshell` in `PATH` and is skipped when `CI` is set.

To opt out on a host, set `auto_rebuild_image = false` in `~/.config/chezmoi/chezmoi.toml`:

```toml
[data.openshell]
auto_rebuild_image = false
```

Builds run locally for now because of CI build and storage constraints.
If local rebuilds become cumbersome, update the [OpenShell image workflow](../.github/workflows/openshell-image.yml) to publish the image to GHCR instead.

## 4. Start normal work without GitHub credentials

For normal work on this public repository, clone it over HTTPS without a provider or token.
Use a fresh isolated guest with native `openshell sandbox create` and a read-only Git policy.
To reuse the same image, CPU/memory limits (`--cpu 4 --memory 4Gi`), and non-secret environment defaults (`MISE_JOBS=2`, `CODEX_HOME=/sandbox/.codex-dispatch`) across launches without wrapper scripts, create a Gateway template in [Optional templates and services](#optional-templates-and-services) and pass `--template dotfiles-task` in place of `--from "$image" --cpu 4 --memory 4Gi` (except when the launch also needs `--env-from`, which cannot be combined with `--template`).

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

> [!NOTE]
> The legacy checkout and snapshot wrappers (`github-check.py`, `sidekick.py`) were retired and removed in favor of native `openshell sandbox create` with `github-read-only.yaml` and SBX private-clone workflows.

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

> [!NOTE]
> The legacy guest delivery wrapper (`delivery.py`), askpass shim (`github-askpass`), profile renderer (`github-delivery-profile.py`), `github-delivery` image stage, and task checkpoint CLI (`task-checkpoint.py`) were retired and removed in favor of GitHub App API workflows (`mkobit-agent-dev`). See the [GitHub App identity design](designs/sandbox-github-app.md).

Use the [GitHub App setup](#enroll-a-github-app-key) to enroll credentials outside worker guests.
The tracked [writer profile](../src/openshell/provider-profiles/github-dotfiles.json) permits Git transport and pull request calls for `mkobit/dotfiles`; see [Start Claude Code for a task](#start-claude-code-for-a-task). The [push policy](../src/openshell/policies/dotfiles/github-push.yaml) permits only Git transport for `mkobit/dotfiles`, not GitHub API calls.
Exact-ID resume returned `list_turns is not supported yet` with Codex 0.171.0 and 0.174.0.
Use NVIDIA [OpenShell sandbox lifecycle documentation](https://docs.nvidia.com/openshell/latest/how-it-works/sandboxes/overview) and the [OpenAI developer commands documentation](https://learn.chatgpt.com/docs/developer-commands?surface=cli) when wiring a scoped launch.

#### Check or rotate the writer

Set `writer_provider` to the name of the GitHub writer provider. This setup gives its profile the same name.
Use these commands to inspect the shared secret endpoint, repository policy, and last token refresh.
The commands report metadata and policy.

```bash
openshell secret get -g openshell-microvm github-app-key -o json
openshell profile export -g openshell-microvm "$writer_provider" -o json
openshell provider refresh status -g openshell-microvm "$writer_provider"
```

Check that the App installation includes only approved repositories.
Keep the App key in a password manager or an owner-only file.
Remove extra plaintext copies after you verify secure storage.
The key can mint tokens for the App installation, so protect it even when each writer has a narrower scope.
Keep a writer's merge route disabled until a specific pull request has approval.

To replace the key, generate a new PEM in GitHub and update `github-app-key` in the Gateway with native `openshell secret` commands.
Run `openshell provider refresh rotate` for each writer and confirm the refresh succeeds.
Revoke the old key in GitHub after the new key works. [GitHub App key management](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/managing-private-keys-for-github-apps)

#### Pilot evidence

On 2026-12-08, the local Gateway minted a token for `chezmoi-skills-writer` using the shared workspace key.
A disposable guest read GitHub checks and passed a dry-run push to `mkobit/chezmoi-skills`.
The Gateway denied an API request to `mkobit/dotfiles`.
The remote test branch was absent after the dry run, and the guest was removed.
The `chezmoi-skills-writer` provider was removed on 2026-12-25, after the pilot ended.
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
The legacy `agy-openshell-auth-init` shell hook was retired and removed; no refresh token or real OAuth secret is written inside the guest, and the Gateway substitutes the short-lived bearer token on permitted `www.googleapis.com` and `daily-cloudcode-pa.googleapis.com` requests.

### Provision the Claude Code provider

Use the tracked [Claude Code provider profile](../src/openshell/provider-profiles/claude-dispatch.json) and [policy](../src/openshell/policies/agents/claude.yaml) to run Claude Code with your Claude membership.
You log in one time on the host. No guest needs a login, and the guest gets only a placeholder.

1. Import the profile:

   ```sh
   openshell profile lint -g openshell-microvm --file src/openshell/provider-profiles/claude-dispatch.json
   openshell profile import -g openshell-microvm --file src/openshell/provider-profiles/claude-dispatch.json
   ```

2. Make a one-year token. [Claude Code token documentation](https://code.claude.com/docs/en/authentication#generate-a-long-lived-token)

   ```sh
   claude setup-token
   ```

   If the browser shows a code, that code is not the token.
   Paste it into the same terminal at "Paste code here".
   The terminal then prints the token, which starts with `sk-ant-oat`.

3. Copy the token from the terminal, and paste it at this Zsh prompt:

   ```sh
   vared -p 'Token: ' -c t
   ```

4. Store the token. This command also removes line breaks that a narrow terminal adds:

   ```sh
   CLAUDE_CODE_OAUTH_TOKEN=${t//[[:space:]]/} openshell provider create -g openshell-microvm --name claude-dispatch --type claude-dispatch --credential CLAUDE_CODE_OAUTH_TOKEN; unset t
   ```

Each year, do steps 2 and 3 again, and then replace the token:

```sh
CLAUDE_CODE_OAUTH_TOKEN=${t//[[:space:]]/} openshell provider update -g openshell-microvm claude-dispatch --credential CLAUDE_CODE_OAUTH_TOKEN; unset t
```

Attach `--provider claude-dispatch` and `--policy src/openshell/policies/agents/claude.yaml` when you create the guest.
Set `CLAUDE_CONFIG_DIR` to an empty directory in `/tmp`, because the shared image contains personal Claude rules and plugins in `/sandbox/.claude`.
Do not use `claude --bare`, because it ignores this token.
A `401 Invalid bearer token` error means that the stored text is not a complete, valid token.

## 5. Codex provider profile (legacy pilot retired)

The legacy `chezmoi-skills` pilot launcher and setup script (`src/openshell/pilots/chezmoi-skills/run.py`, `setup.sh`) were retired and removed in favor of native `openshell sandbox create` and Gateway templates.
Use `openshell profile lint -g openshell-microvm --file src/openshell/provider-profiles/codex-dispatch.json` to check the tracked Codex provider profile before import, which includes both REST endpoints and the `wss://chatgpt.com/backend-api/codex/responses` WebSocket endpoint.
Supply the access token on the host when you create a provider. [Codex provider profile](../src/openshell/provider-profiles/codex-dispatch.json)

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

The guest must stay isolated from the host.
The guest must never have to communicate information or data back to the host.
If a messaging agent wants a response written somewhere, it will state that explicitly.

Run the remaining commands on the host in Bash, except for the guest amend.
Use the trusted full `REVIEWED_COMMIT` from step 4.
Stop if a command block fails.
Use `git fetch` with object validation to import the candidate commit into a private temporary bare repository through the task's authorized remote or repository workflow.
Check the sole parent against the trusted base, then review the full diff and commit message.

```bash
review="$(mktemp -d)" &&
  git -C "$review" init --bare &&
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

> [!NOTE]
> The legacy host signing relay (`src/openshell/tools/sign-commit.py`) and its `--session` mode were retired and removed. Use GitHub App API commits (`mkobit-agent-dev`) for `Verified` signatures without copying host signing keys into worker guests. See the [GitHub App identity design](designs/sandbox-github-app.md).

## 7. Verify and publish from the host

Verify the signed commit in the same host review repository after fetching it through the task's authorized remote or repository workflow.
Check its sole parent, tree, author, committer, and SSH signature.
Compare the signature fingerprint with the fingerprint of the host signing key.
Compare the commit message with the approved message and record the verified commit ID only after all checks pass.

```bash
unset commit_sha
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
If you keep a GitHub App provider, the Gateway continues to renew its token each hour, also when no sandbox uses it.
Remove the temporary review directory after you finish.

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

Create a named Gateway template when tasks reuse the same image, resource limits, and non-secret environment defaults instead of maintaining wrapper scripts. [Sandbox templates](https://docs.nvidia.com/openshell/v0.1.9/how-it-works/sandboxes/templates)

```bash
openshell sandbox template create -g openshell-microvm dotfiles-task \
  --image <tag> \
  --cpu 4 --memory 4Gi \
  --env MISE_JOBS=2 --env CODEX_HOME=/sandbox/.codex-dispatch
```

For `<tag>`, use a built tag such as `dotfiles-openshell-sandbox:local` or `dotfiles-openshell-interactive:<sha>`.
You can also refresh `dotfiles-task` automatically on image input changes; see [Rebuild the image automatically with chezmoi](#rebuild-the-image-automatically-with-chezmoi).
In step 4, replace `--from "$image" --cpu 4 --memory 4Gi` with `--template dotfiles-task`.
Keep `--policy` on the sandbox create command.
If a task needs model access, attach its approved provider to that sandbox.
Do not combine `openshell sandbox create --template` with `--env-from`; use a direct launch with `--from` for a task that needs `--env-from`.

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
