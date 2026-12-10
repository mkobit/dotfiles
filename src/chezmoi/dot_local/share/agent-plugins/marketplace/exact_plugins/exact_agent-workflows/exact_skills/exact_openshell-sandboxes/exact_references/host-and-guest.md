# Host and guest workflow

Run host commands in the home machine's WSL shell. The Gateway is `openshell-microvm`.
Use [the runbook](https://github.com/mkobit/dotfiles/blob/main/docs/openshell-bootstrap.md#2-run-the-stock-guest-smoke-test) for a smoke test and `openshell-doctor` if provisioning fails.
OpenShell 0.1.9 rejected sandbox names longer than 19 characters.

## Start a terminal in a guest

Use `--from <local-image-tag>` to select an image built on the home machine.
Use the policy for the repository and task at creation time.
From the dotfiles checkout, use the dotfiles read-only Git policy and an existing shared image tag.
If you need an image, follow the [shared image build](refresh-skills.md#deploy-a-reviewed-change) and use the tag from that build.
Run Bash without startup files and put shell history in `/tmp` so the shell can work with the read-only `/sandbox` policy.

```bash
image="dotfiles-openshell-sandbox:$(git rev-parse --short HEAD)"
openshell sandbox create -g openshell-microvm --name dotfiles-dev \
  --from "$image" \
  --policy src/openshell/policies/dotfiles/github-read-only.yaml \
  --no-auto-providers --tty -- env HISTFILE=/tmp/dotfiles-bash-history \
  bash --noprofile --norc
```

Run project commands inside the guest terminal.
From another host terminal, use `openshell sandbox exec -g openshell-microvm dotfiles-dev -- <command>` for one command.
To move the interactive session, press Ctrl-P then Ctrl-Q in the owning terminal to detach.
Run `openshell sandbox connect -g openshell-microvm dotfiles-dev` in the next terminal.
A second connection can observe the session while the first terminal owns input.
Detach to keep the shell running.
OpenShell 0.1.9 limits `sandbox download` to `/sandbox`.
If a bundle is in the writable guest checkout, stream it with `sandbox exec -- cat` to a new file in the host repository's `.scratch/` directory.
For bundle review and publication, use [host review](https://github.com/mkobit/dotfiles/blob/main/docs/openshell-bootstrap.md#6-review-and-sign-a-guest-commit).
For private dependency updates, use a source-only snapshot and the [registry policy](https://github.com/mkobit/dotfiles/blob/main/docs/openshell-bootstrap.md#update-dependencies-in-a-private-repository).
Use `--no-keep` for a disposable guest that runs one command.
