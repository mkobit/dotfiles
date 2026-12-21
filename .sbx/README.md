# Private guest environment

This directory defines the repository-owned Docker Sandbox (SBX) environment for unattended coding work:

- [sbxenv.yaml](sbxenv.yaml): private-clone environment using a pinned `sbx-kit-codex` workload digest and the local mixin.
- [kit/spec.yaml](kit/spec.yaml): v3 mixin defining network allowlists and install hooks.
- [kit/Dockerfile](kit/Dockerfile): packages `install.sh` inside the kit image (`FROM scratch`), so installation does not read from a host workspace mount.
- [kit/install.sh](kit/install.sh): installs system packages, bootstraps `mise`, installs pinned tools, and runs `uv sync --all-packages --frozen`.
- [pilot-checklist.md](pilot-checklist.md): manual host checklist for signing-subkey and tracker inputs.

For the host SBX version pin and checksums, see [src/chezmoi/.chezmoidata/bin/sbx.toml](../src/chezmoi/.chezmoidata/bin/sbx.toml).
See the [locked sandbox requirements](../docs/designs/openshell-setup.md#locked-sandbox-requirements-openshell--sbx) for shared OpenShell and SBX goals, empirical probes (including `sbx v0.56.0`), and inventories.
On macOS, use the official `docker/tap/sbx` cask.

## Workload and tools

The mixin keeps the workload's native launch command and runs in a private Git clone (`clone: true`).
Keep one active writer per clone.
Native SBX creates a `sandbox-NAME` Git remote on the host for change recovery.
Preserve guest changes and logs before removing or recreating a guest.

`kit/install.sh` keeps release-age limits enabled (`--before` 21 days for npm `mise`, `minimum_release_age = "7d"` for `mise`, and `UV_EXCLUDE_NEWER = "P7D"` for `uv`).
When you update the `mise` npm pin in `kit/install.sh`, verify its npm publication date against the regression test in [test_sbx_project_environment.py](../tests/integration/test_sbx_project_environment.py).

See [kit compatibility](https://docs.docker.com/ai/sandboxes/customize/use-kits/) and [v3 mixins](https://docs.docker.com/ai/sandboxes/customize/author/tool-mixins/).

## Create and check a guest

SBX `0.53.0` rejects private clone creation from a Git worktree (retest on newer host `sbx` versions before removing this rule).
Run creation from a separate standalone clone of the committed feature branch.
Uncommitted host files are not included in the private clone.

Pass an explicit environment path and consistent guest name.
For `sbx env exec`, put flags before the environment path.
Use `sbx help <command path>` to check CLI syntax.

```sh
sbx env plan .sbx/sbxenv.yaml --name dotfiles-guest
sbx env create .sbx/sbxenv.yaml --name dotfiles-guest
sbx kit inspect ./.sbx/kit --format json
```

`sbx env plan` does not build or validate the v3 source kit.
`sbx kit validate --offline` does not accept v3 source kits on SBX `0.53.0`; follow the [v3 migration guide](https://github.com/docker/sandbox-kit-spec/blob/main/skills/migrate-kit-to-v3/SKILL.md#known-gaps) by building via `env create` and inspecting the built artifact with `sbx kit inspect`.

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
  bd --version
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

Hosted CI checks package structure, shell syntax, private-clone configuration, bootstrap input handling, release-age pin compliance, and the installed SBX CLI version.
It does not build the native v3 kit or boot a guest.

## Required runtime inputs

Before unattended guest work, supply:

- Tracker identity, native sync remote (without credentials), procedure, and allowed issue scope.
  Keep tracker state separate from the private Git clone.
- Repository-scoped GitHub access via native SBX service-secret bindings.
  The token itself must restrict repository access; the sandbox binding does not do that.
  Do not mount a host credential resolver in a guest-writable path.
- Only the dedicated secret signing subkey, copied with native `sbx cp` into the private guest GnuPG directory.
  Keep the primary secret key, exports, and passphrases out of Git, images, command arguments, logs, and task records.

## Prepare a dedicated GPG signing subkey from KeePass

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
