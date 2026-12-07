# Refresh sandbox skills

Build and use images on the home machine.
Use the same local image during development and upload draft skills to the guest checkout.
Use a new image tag when reviewed changes must be part of new guests.
Keep registry publication and new CI deferred for the home-machine rollout.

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
In the trial, OpenShell uploaded one file in 0.21 seconds and a fresh Codex process found it through `skills/list` in about four seconds.

## Deploy a reviewed change

Edit authored skills in the chezmoi source under `src/chezmoi/dot_local/share/agent-plugins/marketplace/exact_plugins/`.
For skills from an upstream archive, update the reviewed Git ref and verified archive SHA-256 in the corresponding entry under `src/chezmoi/.chezmoidata/ai/skills/`.
Preview host changes with `chezmoi diff`, then use `chezmoi apply` and start a new agent session.
The plugin bridge reconciles the agent registrations.
For a scoped apply, apply the skill directory and generated manifests first.
Then run the bridge from the same source and verify the installed plugin version.
If you select the script and files together as explicit targets, the script can run before the new files reach the target.
Use the source and bridge for changes to installed skills.

Build the shared guest image from the reviewed commit on the host, in the Docker engine used by the local Gateway.
From the reviewed dotfiles checkout, run the normal build.

```bash
tag="dotfiles-openshell-sandbox:$(git rev-parse --short HEAD)"
git archive --format=tar HEAD | docker build --platform linux/amd64 \
  -f src/openshell/images/shared/Dockerfile -t "$tag" -
```

Pass `--from "$tag"` on the next guest creation.
Running guests keep their installed plugin versions.
Verify the skill in a fresh guest, with the agent's plugin list and the checksum of the expected skill in its installed cache.
Use the full build for changes to upstream pins, skill selection, plugin additions or removals, tools, and system packages. [Shared image runbook](https://github.com/mkobit/dotfiles/blob/main/docs/openshell-bootstrap.md#3-build-the-sandbox-image-from-tracked-files)

## What the small layer trial proved

An offline build on top of an image from the same base commit applied a one-file edit to an existing authored skill.
The trial used a temporary tracked-source archive with the `.chezmoiexternals` directories omitted.
It used `chezmoi apply --exclude=scripts` for the changed skill, its plugin manifests, and the marketplace manifests and provenance file.
It rendered and ran `.chezmoiscripts/run_after_agent-plugin-bridge.sh.tmpl` from the same source to update the native registrations.
It ran both steps as UID and GID 1000, the guest user, to preserve access to the agent configuration and caches.
Chezmoi still tried to fetch externals when the test used only `--exclude=externals`.

The layer built in 16 seconds, compared with about six minutes for one warm full build during concurrent guest work.
Starting and checking the first guest from the new image took 92 seconds because OpenShell prepared the VM disk.
A fresh guest with a cached disk started in a few seconds.
The checks confirmed the updated cache files for Codex, Claude, and Antigravity and the enabled Codex plugin registration.
Use the small layer result as evidence for existing authored skill text edits.
The normal source build is the supported process for changes that need full convergence.
