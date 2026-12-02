# Host and guest workflow

Run the `openshell` commands in the home machine's WSL shell.
The local Gateway uses the name `openshell-microvm`.
Start with commands that inspect the Gateway and its guests.

```bash
openshell --version
openshell status -g openshell-microvm
openshell sandbox list -g openshell-microvm
```

Check that the Gateway can start a disposable guest.

```bash
openshell sandbox create -g openshell-microvm --name microvm-smoke \
  --no-keep --no-tty --no-auto-providers -- id
```

Expect a non-root UID and exit status `0`.
If provisioning fails, run `openshell-doctor` on the host.
Use `openshell sandbox get -g openshell-microvm <name>` to inspect a named guest.

## Start a terminal in a guest

Use `--from <local-image-tag>` to select an image built on the home machine.
Use the policy for the repository and task at creation time.
For example, from the dotfiles checkout, open a terminal with the dotfiles read-only Git policy and a local image tagged as `dotfiles-openshell-sandbox:local`.

```bash
openshell sandbox create -g openshell-microvm --name dotfiles-dev \
  --from dotfiles-openshell-sandbox:local \
  --policy src/openshell/policies/dotfiles/github-read-only.yaml \
  --no-auto-providers --tty -- bash
```

Run project commands inside the guest terminal.
From another host terminal, use `openshell sandbox exec -g openshell-microvm dotfiles-dev -- <command>` for one command or `openshell sandbox connect -g openshell-microvm dotfiles-dev` to reconnect.
Check `id`, `pwd`, and `git rev-parse HEAD` as applicable before you start work.
OpenShell 0.1.9 rejected a sandbox name longer than 19 characters during a trial.
Use a short name that identifies your guest.

For a public repository, fetch the reviewed commit anonymously into a writable guest path such as `/tmp`.
Use the repository's own checks and give the guest only the network access those checks need.
Use Git to bring in a reviewed public commit or transfer a reviewed bundle from the host for local changes.
Keep project code, test, and docs changes in the checkout.
Keep project-specific tools and system packages in the project's image recipe.
For example, Routine Flow's Weston environment belongs to Routine Flow. [Routine Flow image and policy](https://github.com/mkobit/routine-flow/tree/main/e2e/openshell)

For upstream OpenShell documentation, the navigation check used in the trial was `UV_PYTHON=3.13 uv run tasks/scripts/check_docs_nav.py`.
This selects the Python version used by upstream CI at the reviewed commit despite the checkout's `.python-version` pin.
Use current project instructions when the checked-out revision changes. [Reviewed OpenShell revision](https://github.com/ai-openshell/openshell/tree/c8053c7cce54a9dc1b4996b70ddb525f22197957)

Collect the guest diff or Git bundle for host review.
Review the commit and project checks on the host before you sign, push, or submit a PR when authorized.
For a guest you own, use `openshell sandbox delete -g openshell-microvm <name>` after collecting its output.
Use `--no-keep` for a disposable guest that runs one command.
See the runbook for anonymous checkout and verified host delivery. [OpenShell runbook](https://github.com/mkobit/dotfiles/blob/main/docs/openshell-bootstrap.md)
