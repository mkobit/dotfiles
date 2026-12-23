# Refresh sandbox skills

Upload drafts to a writable guest checkout. Build a new shared image for reviewed changes in new guests.

## Try a draft in a running guest

Put the draft under `<guest-checkout>/.agents/skills/<skill-name>/` from the host:

```sh
guest=dotfiles-dev
checkout=/tmp/dotfiles
skill_name=example-skill
target="$checkout/.agents/skills/$skill_name/SKILL.md"

openshell sandbox exec "$guest" -- mkdir -p "$checkout/.agents/skills/$skill_name"
openshell sandbox upload --no-git-ignore "$guest" ./SKILL.md "$target"
openshell sandbox exec "$guest" -- sha256sum "$target"
```

Pass `--no-git-ignore` with an explicit file so Git ignore rules do not omit the draft, and upload any referenced files.
Start a fresh agent session from the guest checkout to verify discovery.

For a local Codex discovery test under Landlock, pass the tracked policy [chezmoi-skills task policy](https://github.com/mkobit/dotfiles/blob/main/src/openshell/policies/chezmoi-skills/task.yaml) with `--no-auto-providers` instead of modifying live Gateway policy.
Start Codex with `SQLITE_TMPDIR=/tmp TMPDIR=/tmp` if SQLite cannot create temporary files under the restricted policy.

## Deploy a reviewed change

Update the tracked chezmoi source (and verified archive SHA-256 for upstream skills), preview host changes with `chezmoi diff`, and apply from the correct source.
For a scoped apply, apply `~/.local/share/dotfiles-ai/authored` before you run the AI content script; if you pass both as explicit targets, the script can run before the files arrive.

Build the shared image from the reviewed commit using the Gateway's Docker engine (see [the shared image runbook](https://github.com/mkobit/dotfiles/blob/main/docs/openshell-bootstrap.md#3-build-the-sandbox-image-from-tracked-files)).
Existing guests keep their installed plugin versions; launch a new guest with `--from <new-tag>` and verify the plugin list and skill checksum.

For an offline layer that edits only existing authored skill text, omit `.chezmoiexternals` from the temporary source copy because `--exclude=externals` alone can still trigger downloads.
Apply `~/.local/share/dotfiles-ai/authored` with scripts excluded, then run the AI content script from the same source as UID and GID `1000`.
Use a full image build for changes to pins, selected skills, plugin registrations, tools, or OS packages.
