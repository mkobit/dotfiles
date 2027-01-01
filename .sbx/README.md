# Private guest environment

This directory defines the repository-owned Docker Sandbox (SBX) environment for unattended coding work:

- [sbxenv.yaml](sbxenv.yaml): repository environment using the built-in `codex` agent selector, `clone: true` (creates a private guest Git clone from `..`), the local multi-agent v3 mixin (`./kit`), and the shared `beads` and `agent-codex` mixins. It contains no `docker.io` image references.
- [kit/spec.yaml](kit/spec.yaml): shared v3 mixin defining toolchain network allowlists and install hooks for `codex`, `claude`, and `shell` guests.
- [kit/Dockerfile](kit/Dockerfile): pre-stages `mise`, `uv`, `chezmoi`, and `python` and packages `install.sh` inside the kit image (`FROM scratch`), so installation does not read from a host workspace mount.
- [kit/install.sh](kit/install.sh): installs missing system packages, trusts `.mise/config.toml`, and runs `uv sync --frozen`.

For the host SBX version pin and checksums, see [src/chezmoi/.chezmoidata/bin/sbx.toml](../src/chezmoi/.chezmoidata/bin/sbx.toml).
See [sandbox isolation](../docs/designs/sandbox-isolation.md) for the requirements and the limits.
Chezmoi installs the release archive on Linux and macOS.

## Workload and tools

The mixin keeps the selected workload's native launch command.
[sbxenv.yaml](sbxenv.yaml) defaults to `clone: true` (creating a private guest Git clone from `..`).
Run the tracked environment from a fresh clone, not from your own checkout or a Git worktree.
The guest can read every file in the mounted directory at `/run/sandbox/source`, including untracked and ignored files; `clone: true` does not prevent this.
Use `clone: false` in a separate local environment file when you want a direct host mount.
The same `./kit` mixin supports multiple agents:

- `codex`: default active runner in [sbxenv.yaml](sbxenv.yaml).
- `claude`: starts with the same mixin via `sbx create claude --kit ./.sbx/kit` or by setting `agent: claude` in a local environment file.
  This built-in agent does not accept a Claude membership login. To run Claude Code, [start a sandbox for a task](#start-a-sandbox-for-a-task).
  See [membership logins in guests](../docs/evals/guest-logins.md).
- `shell`: supported for manual debugging via `sbx create shell --kit ./.sbx/kit`.
- `agy`: not in this environment. [Start a sandbox for a task](#start-a-sandbox-for-a-task).

Keep one active writer per clone.
Native SBX creates a `sandbox-NAME` Git remote on the host for change recovery.
Preserve guest changes and logs before removing or recreating a guest.

`kit/Dockerfile` keeps release-age limits enabled (`--before` 21 days for npm `mise`, `minimum_release_age = "7d"` for `mise`, and `UV_EXCLUDE_NEWER = "P7D"` for `uv`).
[Renovate](../src/renovate/README.md#sbx-kits) updates the kit pins. The tests compare the shared pins and check both Linux checksums for Beads.

See [kit compatibility](https://docs.docker.com/ai/sandboxes/customize/use-kits/) and [v3 mixins](https://docs.docker.com/ai/sandboxes/customize/author/tool-mixins/).

## Start a sandbox for a task

Run these commands from the root of the repository:

```sh
sbx env run                 # interactive Codex session
sbx env run -- "$prompt"    # one task
sbx env rm                  # remove the sandbox and its token
```

For Claude Code, add `--env-arg agent=claude` to `sbx env run`. It uses the same sandbox as Codex.
For Antigravity CLI, add `--name NAME --env-arg agent=agy` to each command, because only its own sandbox can use the Google login.

Add `--name NAME` to each command to use more than one sandbox.
SBX merges [`~/.sbxenv.yaml`](../src/chezmoi/dot_sbxenv.yaml) with the repository's [`sbxenv.yaml`](../sbxenv.yaml).
The first file has the agents, the kits, the GitHub token, and the commands that the guest runs. The second file selects the repository.
The guest clones from GitHub and mounts no host files, so push your work first if the guest needs it.
The `sbx-sandboxes` skill describes the arguments, the prompt rules, and removal.

The kits do not contain eza, so the eza alias tests are skipped in this guest.
The token does not prevent a merge; see [separation of authoring and merge permissions](../docs/designs/sandbox-github-app.md#separation-of-authoring-and-merge-permissions).

To test changes to this directory's kit, use the tracked environment in the next section.

## Create and check a guest

SBX `0.57.0` rejects private clone creation from a Git worktree (`--clone is not supported when run from a Git worktree`).
Run creation from a fresh clone of the committed feature branch.
The guest's Git clone does not include uncommitted host files, but the guest can still read them at `/run/sandbox/source`.

Pass an explicit environment path and consistent guest name.
For `sbx env exec`, put flags before the environment path.
Use `sbx help <command path>` to check CLI syntax.

```sh
sbx kit validate ./.sbx/kit
sbx env plan .sbx/sbxenv.yaml --name dotfiles-guest
sbx env create .sbx/sbxenv.yaml --name dotfiles-guest
sbx kit inspect ./.sbx/kit --format json
```

`sbx env plan` does not build or validate the v3 source kit.
On SBX `0.57.0`, `sbx kit validate ./.sbx/kit` builds and validates the local v3 source kit using the `sbx-kit-builder` sandbox (exit 0).
`sbx kit validate --offline ./.sbx/kit` exits 1 because `--offline` disables the kit builder.

`sbx env create` prepares the guest without starting a coding task.
Verify the guest directly with `sbx env exec`:

```sh
sbx env exec --name dotfiles-guest .sbx/sbxenv.yaml -- sh -c '
  set -eu
  cd "${WORKSPACE_DIR:?}"
  test -d .git
  git rev-parse --show-toplevel
  git rev-parse --absolute-git-dir
  git rev-parse HEAD
  git branch --show-current
  git remote -v
  git status --porcelain
  mise --version
  uv --version
  python3 --version
  chezmoi --version
  gh --version
  gpg --version
  codex --version
  mise exec -- uv sync --frozen
  git diff --exit-code -- uv.lock
  mise run verify
'
```

For Chezmoi apply checks inside a guest, set `CI=1` and pass separate temporary paths for `--destination`, `--config`, `--cache`, and `--persistent-state`.
Do not apply to the host or guest home directory during verification.
Note whether you pass `--exclude=scripts,externals`; a limited apply does not prove scripts or external downloads.

## CI and local checks

```sh
mise run test:workflow
mise run verify
mise exec -- uv run --frozen pytest tests/integration/sandboxes/test_sbx_project_environment.py
```

Hosted CI checks package structure, shell syntax, private-clone configuration, bootstrap input handling, release-age settings, and the installed SBX CLI version.
It does not build the native v3 kit or boot a guest.

## Required runtime inputs

Before unattended guest work, supply:

- Tracker identity, native sync remote (without credentials), procedure, and allowed issue scope.
  Keep tracker state separate from the private Git clone.
- Repository-scoped GitHub access via native SBX service-secret bindings.
  Use the host `github-app-mint-token` helper to supply a short-lived, single-repository GitHub App installation token (see [GitHub App token brokerage](../docs/designs/sandbox-github-app.md)).
  The token itself must restrict repository access; the sandbox binding does not do that.
  Do not mount a host credential resolver in a guest-writable path.
- Do not copy human signing keys or `~/.config/github-apps/*.pem` into worker guests.
  The preferred signing direction is a GitHub App with GitHub-managed `Verified` signatures (see [commit signatures](../docs/designs/sandbox-github-app.md#commit-signatures)).
  Keep primary secret keys, exports, and passphrases out of Git, images, command arguments, logs, and task records.
