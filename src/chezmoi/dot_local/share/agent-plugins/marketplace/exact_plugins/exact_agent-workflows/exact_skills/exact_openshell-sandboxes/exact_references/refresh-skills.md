# Refresh sandbox skills

Upload drafts to a writable guest checkout. Use a new image for reviewed changes in new guests.

## Try a draft in a running guest

Put the skill in the guest checkout's `.agents/skills/<skill-name>/` directory.
Run the next commands on the host.
Use a writable guest checkout and the name of your running guest.

```bash
guest=dotfiles-dev
checkout=/tmp/dotfiles
skill_name=example-skill
target="$checkout/.agents/skills/$skill_name/SKILL.md"

openshell sandbox exec -g openshell-microvm "$guest" -- \
  mkdir -p "$checkout/.agents/skills/$skill_name"
openshell sandbox upload -g openshell-microvm --no-git-ignore \
  "$guest" ./SKILL.md "$target"
openshell sandbox exec -g openshell-microvm "$guest" -- \
  sha256sum "$target"
```

Use `--no-git-ignore` with an explicit file so Git ignore rules cannot omit the draft.
Upload any additional files that the skill uses.
Start a fresh agent session from the guest checkout and check that it discovers the skill.
This is a project-scoped draft.
Keep the reviewed version in the chezmoi source.

For Codex, the guest policy must permit writes to its runtime state directory.
For a local discovery test, create a disposable guest from the shared image with this policy and `--no-auto-providers`.
Save the policy on the host and pass its path to `sandbox create --policy`.

```yaml
version: 1
filesystem_policy:
  read_only:
    - /bin
    - /usr
    - /lib
    - /proc
    - /dev/urandom
    - /etc
    - /var/log
    - /sandbox
  read_write:
    - /sandbox/.codex
    - /tmp
    - /dev/null
landlock:
  compatibility: hard_requirement
network_policies: {}
```
Start Codex with `SQLITE_TMPDIR=/tmp TMPDIR=/tmp` if SQLite cannot create temporary files under a restricted guest policy.
Do not change the live Gateway policy to test a draft.

## Deploy a reviewed change

Update the chezmoi source. For upstream skills, update the reviewed ref and verified archive SHA-256.
Preview host changes with `chezmoi diff`, apply from the correct source, and start a fresh agent session.
For a scoped apply, apply the skill and manifests before running the plugin bridge. With all three as explicit targets, the bridge can run before the files arrive.

Build from the reviewed commit using the Docker engine for the home machine Gateway. See [the shared image runbook](https://github.com/mkobit/dotfiles/blob/main/docs/openshell-bootstrap.md#3-build-the-sandbox-image-from-tracked-files).
Use the new tag with `--from`; existing guests keep their installed plugin versions. Check the new guest's plugin list and installed skill checksum.

For an offline layer that changes only existing authored skill text, omit `.chezmoiexternals` from the temporary source copy. `--exclude=externals` alone can still trigger downloads.
Apply the skill and its plugin and marketplace manifests with scripts excluded. Run the plugin bridge from the same source after apply.
Run both as the guest user (UID and GID 1000 for the shared image) so the guest can use the config and cache.
Use the full build for changes to pins, selected skills, plugin registrations, tools, or system packages.
