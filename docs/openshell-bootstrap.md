# OpenShell host bootstrap and sandbox workflow

This guide covers OpenShell 0.1.12 on WSL 2, which runs Claude Code in a disposable guest.
To start a task on a host that is already set up, use the next section. The numbered sections are the host setup.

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

OpenShell runs only Claude Code here. Use [SBX](../.sbx/README.md#start-a-sandbox-for-a-task) for Codex.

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

### Set up the GitHub App

SBX and OpenShell guests get their GitHub access from tokens of one private GitHub App.
Install the App on the repositories that need it, with Contents write, Pull requests write, and Checks read. [GitHub App settings](https://github.com/settings/apps)

Save its private key as `~/.config/github-apps/mkobit-agent-dev.pem`, readable only by your user.
Then run `chezmoi init` in a terminal, opt in to the GitHub App setup, and enter the client ID and the installation ID.
`chezmoi apply ~/.config/github-apps` writes `mkobit-agent-dev.json`, which [`github-app-mint-token`](designs/sandbox-github-app.md) reads. It contains no secret.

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

The image provides `/usr/bin/git` and the `/sandbox` environment, which contains the shared agent configuration.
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

## Provision the Claude Code provider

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
