# Launch and templates

These notes apply to NVIDIA OpenShell `0.1.12`.
Use the configured default Gateway; pass `-g <gateway>` or set `OPENSHELL_GATEWAY` only when targeting a non-default Gateway.
Run `openshell doctor` if provisioning fails, and see the [smoke test](https://github.com/mkobit/dotfiles/blob/main/docs/openshell-bootstrap.md#2-run-the-stock-guest-smoke-test).

## Gateway templates

Create a Gateway template with `openshell sandbox template create` when tasks share an image tag, microVM sizing, and non-secret `--env` defaults instead of maintaining wrapper scripts.

```sh
openshell sandbox template create dotfiles-task \
  --image "$image_tag" --cpu 4 --memory 4Gi \
  --env MISE_JOBS=2
```

Pass `--cpu 4 --memory 4Gi` and `MISE_JOBS=2` when running `mise` or project builds inside the microVM.
Then launch guests with `openshell sb create --template dotfiles-task --policy <policy> [--provider <provider>]`.
Use `--no-keep` for a disposable guest that runs one command.

## Start an agent on a repository task

Use the tested command in [Start Claude Code for a task](https://github.com/mkobit/dotfiles/blob/main/docs/openshell-bootstrap.md#start-claude-code-for-a-task).
Give it to the user with the values filled in. There is no launch wrapper.
For another repository, keep the steps and change these parts:

- Copy the `github-dotfiles` profile with the new repository path and a new ID. Keep the merge route out.
- Change the clone URL and the setup commands to the ones that the repository uses.
- Keep the Beads steps and `BEADS_ACTOR` only when the repository has a `.beads` directory.

Attach one provider for each layer: agent, GitHub access, and each package registry.
The GitHub token is for one repository and expires after one hour. Never copy `~/.config/github-apps/*.pem` or a signing key into a guest.
Start the guest with `--detach -- sleep infinity`, because a guest whose main process is finished refuses `sandbox exec`.

## Interactive terminals

Open a terminal in a running guest with `openshell sandbox exec`. Pass `--tty` and `--workdir` explicitly because upload paths do not set the working directory, and launch Zsh so chezmoi startup files load:

```sh
openshell sandbox exec --tty --workdir "$guest_checkout" "$sandbox_name" -- /usr/bin/zsh -il
```

Press `Ctrl-P` then `Ctrl-Q` to detach without stopping the shell, and run `openshell sandbox connect "$sandbox_name"` to reattach from another terminal.

## Claude Code only

Use OpenShell for Claude Code. Use SBX for Codex. The Antigravity CLI has no supported guest.
Attach `claude-dispatch` with `src/openshell/policies/agents/claude.yaml`, set `CLAUDE_CONFIG_DIR` to an empty directory in `/tmp`, and use `--dangerously-skip-permissions` only in this disposable guest.
Do not log in inside the guest. See [Claude Code provider setup](https://github.com/mkobit/dotfiles/blob/main/docs/openshell-bootstrap.md#provision-the-claude-code-provider).

## Teardown and pruning

Treat sandboxes as ephemeral and remove them after each task or swarm finishes to reclaim disk space.

- Use `--no-keep` on `openshell sb create` when a disposable guest runs one command.
- Save any required logs (`openshell logs <sandbox> --source sandbox`) before removal because OpenShell discards guest logs on delete.
- Confirm no sandboxes are needed (`openshell sandbox list`), then delete completed or stopped guests: `openshell sandbox delete <sandbox>`.
- Then delete each provider and profile that you created for the task: `openshell provider delete <provider>`, then `openshell profile delete <profile>`. Sandbox deletion keeps them, and the Gateway continues to renew GitHub App tokens. Keep shared providers, such as `claude-dispatch`.
- In the dotfiles repository, `mise run openshell:update-template` builds the image, updates `dotfiles-task`, and deletes older commit-tagged images. `chezmoi apply` does not. If you delete images by hand, keep the active `dotfiles-task` tag and `dotfiles-openshell-sandbox:local`.
