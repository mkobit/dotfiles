# Private guest environment

This directory defines the repository-owned Docker Sandbox (SBX) environment for unattended coding work:

- [sbxenv.yaml](sbxenv.yaml): repository environment using the built-in `codex` agent selector, `clone: true` (creates a private guest Git clone from `..`), the local multi-agent v3 mixin (`./kit`), and the shared `beads` and `agent-codex` mixins. It contains no `docker.io` image references.
- [kit/spec.yaml](kit/spec.yaml): shared v3 mixin defining toolchain network allowlists and install hooks for `codex`, `claude`, `shell`, and future `agy` guests.
- [kit/Dockerfile](kit/Dockerfile): pre-stages `mise`, `uv`, `chezmoi`, and `python` and packages `install.sh` inside the kit image (`FROM scratch`), so installation does not read from a host workspace mount.
- [kit/install.sh](kit/install.sh): installs missing system packages, trusts `.mise/config.toml`, and runs `uv sync --all-packages --frozen`.
- [pilot-checklist.md](pilot-checklist.md): manual host checklist for signing-subkey and tracker inputs.

For the host SBX version pin and checksums, see [src/chezmoi/.chezmoidata/bin/sbx.toml](../src/chezmoi/.chezmoidata/bin/sbx.toml).
See the [sandbox isolation design](../docs/designs/sandbox-isolation.md) for shared OpenShell and SBX requirements, empirical probes, boundaries, and inventories.
See the [SBX multi-agent kit design](../docs/designs/sandbox-sbx-kit.md) for the non-`docker.io` kit layout, probe results, and `[UNVERIFIED]` items.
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
  SBX `0.57.0` cannot set up a Claude membership login on the host, so this repository has no supported Claude login for SBX.
  See [membership logins in guests](../docs/evals/guest-logins.md).
- `shell`: supported for manual debugging via `sbx create shell --kit ./.sbx/kit`.
- `agy`: planned placeholder only until upstream login, file-binding, and file-copying issues are fixed.

Keep one active writer per clone.
Native SBX creates a `sandbox-NAME` Git remote on the host for change recovery.
Preserve guest changes and logs before removing or recreating a guest.

`kit/Dockerfile` keeps release-age limits enabled (`--before` 21 days for npm `mise`, `minimum_release_age = "7d"` for `mise`, and `UV_EXCLUDE_NEWER = "P7D"` for `uv`).
[Renovate](../src/renovate/README.md#sbx-kits) updates the kit pins. The tests compare the shared pins and check both Linux checksums for Beads.

See [kit compatibility](https://docs.docker.com/ai/sandboxes/customize/use-kits/) and [v3 mixins](https://docs.docker.com/ai/sandboxes/customize/author/tool-mixins/).

## Start a sandbox for a task

This is this repository's starter for the `sbx-sandboxes` skill.
It uses the kits that `chezmoi apply` installs, mounts an empty directory, and clones the repository in the guest.
Set `task` to a short sandbox name and `prompt` to the task, then paste the command.

```sh
dir="$HOME/.cache/sbx-work/$task"; kits="$HOME/.local/share/sbx-kits"; mkdir -p "$dir" &&
  sbx create codex "$dir" --name "$task" --env BEADS_ACTOR="codex-sbx-$task" --kit "$kits/personal-base" --kit "$kits/agent-codex" --kit "$kits/beads" --kit "$kits/python" &&
  sbx secret set github --sandbox "$task" --command "$(command -v github-app-mint-token) --repo mkobit/dotfiles --profile read" &&
  sbx exec "$task" git clone https://github.com/mkobit/dotfiles.git /home/agent/repo &&
  sbx exec -w /home/agent/repo "$task" sh -c 'chmod 700 .beads && bd bootstrap --yes' &&
  sbx run --name "$task" -w /home/agent/repo -- exec --dangerously-bypass-approvals-and-sandbox "$prompt"
```

After each run, also after a run that failed, release the Beads claims that the worker still holds:

```sh
sbx exec -w /home/agent/repo "$task" sh -c 'ids=$(bd list --assignee "$BEADS_ACTOR" --status in_progress --limit 0 --json | jq -r ".[].id"); [ -z "$ids" ] || { bd unclaim $ids && bd dolt pull && bd dolt push; }'
```

Do this before you remove the sandbox. It changes only the claims of this worker, and does nothing when there are none.

In the prompt, tell the agent to run `mise trust`, `mise install`, and `uv sync --all-packages --frozen` before the checks.
The kits do not contain Node, so the `browser_sync` bookmarklet tests fail in this guest.

Use `--profile author` only when the task opens a pull request.
Tell the worker not to merge, or tell it that it may use `gh pr merge --auto --squash` if you permit that.
The token does not enforce this difference; see [separation of authoring and merge permissions](../docs/designs/sandbox-github-app.md#separation-of-authoring-and-merge-permissions).
Each worker has its own Beads actor, `codex-sbx-$task`, so its issues, comments, and claims show which sandbox made them.
Tell the worker if it may change Beads.
If it may, use `--profile author`, and tell it to close or unclaim its issue and to run `bd dolt push` at the end.
If it may not, use the `read` token, which cannot push Beads, put the task text in the prompt, and update Beads on the host.
Remove the sandbox with `sbx rm --force "$task"`.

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
  mise exec -- uv sync --all-packages --frozen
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
mise exec -- uv run --frozen pytest tests/integration/test_sbx_project_environment.py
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
  The preferred signing direction is a GitHub App with GitHub-managed `Verified` signatures (see [sandbox-isolation.md](../docs/designs/sandbox-isolation.md#guest-signing-key-boundary)).
  Keep primary secret keys, exports, and passphrases out of Git, images, command arguments, logs, and task records.

## Prepare a dedicated GPG signing subkey from KeePass (historical reference)

This procedure is kept as historical reference only. Do not copy human signing keys or `~/.config/github-apps/*.pem` into worker guests.

Run these steps in one trusted host terminal outside every sandbox and repository mount.
Keep the original KeePass backup unchanged.
Use isolated keyrings so you do not modify your normal GnuPG directory.
See the [GnuPG key-management manual](https://www.gnupg.org/documentation/manuals/gnupg/OpenPGP-Key-Management.html) and [gpg reference](https://www.gnupg.org/documentation/manuals/gnupg26/gpg.1.html).

### 1. Inspect the backup

Create a private setup directory and export the KeePass GPG attachment to the printed path:

```sh
umask 077
signing_setup=$(mktemp -d "${XDG_RUNTIME_DIR:-/tmp}/sbx-signing.XXXXXX")
source_ring="$signing_setup/source-ring"
check_ring="$signing_setup/check-ring"
mkdir -m 700 "$source_ring" "$check_ring"
printf 'Export the KeePass GPG attachment to: %s\n' "$signing_setup/backup.asc"
```

Do not export the KeePass database itself, and do not paste key contents into a terminal or chat.
Inspect the backup before importing it into the isolated keyring:

```sh
gpg --homedir "$source_ring" --import-options show-only --dry-run \
  --import "$signing_setup/backup.asc"
gpg --homedir "$source_ring" --import "$signing_setup/backup.asc"
gpg --homedir "$source_ring" --list-secret-keys --with-subkey-fingerprint
```

Check the primary-key marker:

- `sec`: primary private key is available.
- `sec#`: primary private key is absent (cannot create a new subkey).
- `sec>`: primary private key is on a smartcard (card required).

Stop if the primary private key is unavailable. Do not reuse your normal signing subkey.

### 2. Create the sandbox subkey

Set `primary_fpr` to the full primary-key fingerprint, then add a signing-only subkey expiring in one year:

```sh
primary_fpr='REPLACE_WITH_FULL_PRIMARY_FINGERPRINT'
gpg --homedir "$source_ring" --quick-add-key "$primary_fpr" ed25519 sign 1y
gpg --homedir "$source_ring" --list-secret-keys --with-subkey-fingerprint "$primary_fpr"
```

Enter the passphrase only at the GPG prompt.
Copy the full fingerprint of the new Ed25519 `[S]` subkey into `sandbox_subkey_fpr`, export that exact subkey (keep the trailing `!`), and verify it in a second isolated keyring:

```sh
sandbox_subkey_fpr='REPLACE_WITH_NEW_SUBKEY_FINGERPRINT'
gpg --homedir "$source_ring" --armor \
  --output "$signing_setup/selected-subkey.asc" \
  --export-secret-subkeys "${sandbox_subkey_fpr}!"
gpg --homedir "$check_ring" --import "$signing_setup/selected-subkey.asc"
gpg --homedir "$check_ring" --list-secret-keys --with-subkey-fingerprint "$primary_fpr"
```

Confirm `sec#` for the primary key and exactly one usable private subkey (the selected `[S]` subkey).
Other public subkeys and `ssb#` entries are permitted. Stop if any other private subkey is usable.

### 3. Prepare unattended signing

To let the guest sign after a restart without a prompt, remove the passphrase only from the isolated copy:

```sh
gpg --homedir "$check_ring" --change-passphrase "$primary_fpr"
```

Enter the old passphrase, then leave the new passphrase empty and confirm.
Stop if you do not want a passphrase-free signing subkey copy.
This copy can sign for any repository until it expires or you revoke it; GitHub token permissions restrict where the guest can push.

Export the isolated signing subkey and the updated public certificate:

```sh
gpg --homedir "$check_ring" --armor \
  --output "$signing_setup/sandbox-signing.asc" \
  --export-secret-subkeys "${sandbox_subkey_fpr}!"
gpg --homedir "$source_ring" --armor \
  --output "$signing_setup/public.asc" --export "$primary_fpr"
chmod 600 "$signing_setup/sandbox-signing.asc"
```

### 4. Check signing without a cached passphrase

Verify in a fresh isolated keyring after stopping `gpg-agent`:

```sh
proof_ring="$signing_setup/proof-ring"
mkdir -m 700 "$proof_ring"
gpg --homedir "$proof_ring" --import "$signing_setup/sandbox-signing.asc"
gpg --homedir "$proof_ring" --list-secret-keys --with-subkey-fingerprint "$primary_fpr"
printf 'Sandbox signing bootstrap check\n' > "$signing_setup/proof.txt"
gpgconf --homedir "$proof_ring" --kill gpg-agent
gpg --homedir "$proof_ring" --batch --pinentry-mode error \
  --local-user "${sandbox_subkey_fpr}!" \
  --output "$signing_setup/proof.sig" --detach-sign "$signing_setup/proof.txt"
gpg --homedir "$proof_ring" --batch --status-fd 1 \
  --verify "$signing_setup/proof.sig" "$signing_setup/proof.txt"
```

Confirm `sec#`, a single usable private subkey, and a `VALIDSIG` line naming `sandbox_subkey_fpr`.
Stop before guest import if signing prompts or fails.

### 5. Save and hand back the selected subkey

Save `sandbox-signing.asc`, `public.asc`, the subkey fingerprint, and the expiry in a separate KeePass entry.
Do not replace the primary-key backup.
Provide only the public fingerprint and the local path to `sandbox-signing.asc`.
Register only `public.asc` with GitHub; never upload either private-key export.

After backup and guest checks finish, stop the GPG agents in the setup directory and remove `$signing_setup`.
Never remove your normal GnuPG directory or the original KeePass backup.
