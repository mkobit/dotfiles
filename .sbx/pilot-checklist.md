# Manual guest setup checklist

Prepare the two inputs below on the host before starting unattended guest work.
Keep private keys, passwords, and tokens out of chat, logs, and the repository.

## 1. Prepare the signing subkey

Use the [GPG subkey guide](README.md#prepare-a-dedicated-gpg-signing-subkey-from-keepass) in one trusted host terminal.

- [ ] [Inspect the KeePass backup](README.md#1-inspect-the-backup). Stop if the primary private key is unavailable.
- [ ] [Create the dedicated signing subkey](README.md#2-create-the-sandbox-subkey). Confirm `sec#` and a single usable private `[S]` subkey.
- [ ] [Prepare unattended signing](README.md#3-prepare-unattended-signing). Remove the passphrase only from the isolated copy.
- [ ] [Check signing without a cached passphrase](README.md#4-check-signing-without-a-cached-passphrase). Stop if signing prompts or fails.
- [ ] [Save the files in a separate KeePass entry](README.md#5-save-and-hand-back-the-selected-subkey). Keep the original backup unchanged.

## 2. Identify the existing tracker

- [ ] Provide the existing tracker identity and location.
- [ ] Provide the native sync remote name and location (without credentials).
- [ ] Link or provide the project procedure for replica setup, sync, claim, and close.
- [ ] Provide the allowed issue or queue scope and acceptance criteria.

## Return the inputs

Send the file path, never private-key contents, passwords, or tokens:

```text
Signing subkey fingerprint: <full public fingerprint>
Local private-subkey file path: <absolute path to sandbox-signing.asc>
Tracker identity and location: <existing tracker name and location>
Native sync remote: <remote name and location without credentials>
Tracker procedure: <document link or setup, sync, claim, and close steps>
Allowed issue or queue scope: <issue or scope with acceptance criteria>
```

## After handoff

The agent copies only the selected private subkey into the guest with `sbx cp`, configures the Git signing identity, verifies signed commits before and after a guest restart, and checks tracker sync.
Register only `public.asc` with GitHub if needed, and complete any interactive GitHub login locally.

After backup and guest checks finish, follow the [cleanup step](README.md#5-save-and-hand-back-the-selected-subkey).
Never remove the original KeePass backup or your normal GnuPG directory.
