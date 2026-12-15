# Host and guest workflow

Run host commands in the home machine's WSL shell. The Gateway is `openshell-microvm`.
Use [the runbook](https://github.com/mkobit/dotfiles/blob/main/docs/openshell-bootstrap.md#2-run-the-stock-guest-smoke-test) for a smoke test and `openshell-doctor` if provisioning fails.
OpenShell 0.1.9 rejected sandbox names longer than 19 characters.

## Standalone kickoff with `openshell-run`

Use `openshell-run` for any GitHub repository (`OWNER/REPO`) at a full 40-character commit SHA across autonomous (`--mode codex`, default), human (`--mode interactive`), and HITL (`--provider`, `--sign-session`) workflows.

- **Image tags and sizing**: Defaults to `--image dotfiles-openshell-interactive:bc60774d`, `--cpu 4`, `--memory 4Gi`, and guest `MISE_JOBS=2`. Pass `--image <tag>` (for example `dotfiles-openshell-sandbox:local` or `dotfiles-openshell-interactive:<sha>`) when targeting a different local build.
- **Locked toolchains (`--mise-lock`)**: Pass `--mise-lock /path/to/mise.lock` so `openshell-run` generates least-privilege `project_packages` rules for pinned tool releases and binaries alongside `mise.jdx.dev`, `release-assets.githubusercontent.com`, and `registry.npmjs.org`.
- **Non-interactive Codex isolation**: `codex` mode attaches a temporary provider from `codex-dispatch.json` (which permits REST plus the `/backend-api/codex/responses` WebSocket endpoint), writes auth under isolated writable `CODEX_HOME=/sandbox/.codex-dispatch`, and runs `codex -a never exec --sandbox danger-full-access --skip-git-repo-check --ephemeral --ignore-user-config`.
- **Session signing and cleanup**: Pass `--sign-session` to run `sign-commit.py --session` in the background against `/tmp/project` (up to 10 commits and 3600s by default; requires host `user.name`, `user.email`, and passphrase-free SSH `user.signingkey`). `openshell-run` deletes its disposable sandbox on exit; use `--provider` for authorized in-session delivery or use a manual `sandbox create` when retaining the sandbox for host bundle review.

```bash
openshell-run --mode interactive --repo mkobit/dotfiles --commit "$reviewed_commit" \
  --mise-lock .mise/mise.lock --sign-session
```

## Start a terminal in a guest

After the repository is present in a running shared-image guest, use `sandbox exec` to open a separate terminal. Pass `--tty` and set `--workdir` to the verified guest checkout path. Select Zsh explicitly so its chezmoi startup files load. The upload destination does not set the working directory.

```bash
openshell -g openshell-microvm sandbox exec --tty --workdir "$guest_checkout" \
  "$sandbox_name" -- /usr/bin/zsh -il
```

For a coding agent, attach the enrolled model provider at launch. Host sign-in alone does not attach a provider. For Antigravity CLI, use the native [Antigravity provider setup](https://github.com/mkobit/dotfiles/blob/main/docs/openshell-bootstrap.md#provision-the-antigravity-cli-provider) and verify that AGY can make a model call before calling the terminal ready. [Antigravity provider and policy](https://github.com/mkobit/dotfiles/blob/main/docs/designs/openshell-setup.md#4-verify-skills-and-subagents-in-coding-tasks)

### Read-only dotfiles probe

Use `--from <local-image-tag>` to select an image built on the home machine (such as `dotfiles-openshell-interactive:bc60774d` or `dotfiles-openshell-sandbox:local`).
Use the policy for the repository and task at creation time, and pass `--cpu 4 --memory 4Gi` when running `mise` or project builds.
From the dotfiles checkout, use the dotfiles read-only Git policy and an existing shared image tag.
If you need an image, follow the [shared image build](refresh-skills.md#deploy-a-reviewed-change) and use the tag from that build.
Run Bash without startup files and put shell history in `/tmp` so the shell can work with the read-only `/sandbox` policy.

```bash
image="dotfiles-openshell-interactive:bc60774d" # Or dotfiles-openshell-sandbox:local
openshell sandbox create -g openshell-microvm --name dotfiles-dev \
  --from "$image" --cpu 4 --memory 4Gi \
  --policy src/openshell/policies/dotfiles/github-read-only.yaml \
  --no-auto-providers --tty -- env HISTFILE=/tmp/dotfiles-bash-history \
  bash --noprofile --norc
```

Run project commands inside the guest terminal.
For a repository command from another host terminal, pass `--workdir` with the guest checkout path.
To move the interactive session, press Ctrl-P then Ctrl-Q in the owning terminal to detach.
Run `openshell sandbox connect -g openshell-microvm dotfiles-dev` in the next terminal.
A second connection can observe the session while the first terminal owns input.
Detach to keep the shell running.
OpenShell 0.1.9 limits `sandbox download` to `/sandbox`.
If a bundle is in the writable guest checkout, stream it with `sandbox exec -- cat` to a new file in the host repository's `.scratch/` directory.
For bundle review and publication, use [host review](https://github.com/mkobit/dotfiles/blob/main/docs/openshell-bootstrap.md#6-review-and-sign-a-guest-commit).
For private dependency updates, use a source-only snapshot and the [registry policy](https://github.com/mkobit/dotfiles/blob/main/docs/openshell-bootstrap.md#update-dependencies-in-a-private-repository).
Use `--no-keep` for a disposable guest that runs one command.
