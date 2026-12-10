# Repository setup

The project owns its tracked `.sbx/sbxenv.yaml`, kit, tools, services, and checks.
Use [repository bootstrap](../../repo-bootstrap/SKILL.md) for task setup and [SBX orchestrator](../../sbx-orchestrator/SKILL.md) to launch a worker.

## Native kit composition

Use a pinned native v3 workload and a repository-owned v3 tool mixin. Keep the workload's native agent launch command.
See the [kit guide](https://docs.docker.com/ai/sandboxes/customize/use-kits/) and [tool mixin guide](https://docs.docker.com/ai/sandboxes/customize/author/tool-mixins/).

The environment selects the workload, mixin, and workspace mode. See [environment files](environment-files.md) for ports and mount rules.
Declare mixin capabilities in `.sbx/kit/spec.yaml` and package installation code in `.sbx/kit/Dockerfile`, without host-only paths.
Declare the package and runtime domains the kit needs in the network policy.
Use install lifecycle commands with the intended guest user and workspace. Leave tool trust and frozen dependencies ready before task work.

## Lifecycle

Keep the reviewed Linux SBX `0.53.0` pin and checksums unless the task assigns an upgrade.
SBX `0.53.0` rejects private clone creation from a Git worktree. Use a standalone clone of the committed feature branch as the source and verify its branch and commit. Keep that clone because it owns the recovery remote.
For a missing guest or changed setup, inspect the plan before creating or updating the guest:

```sh
task_sandbox="${SBX_SANDBOX_NAME:?Set SBX_SANDBOX_NAME to the task sandbox name}"
sbx env plan .sbx/sbxenv.yaml --name "$task_sandbox"
sbx env create .sbx/sbxenv.yaml --name "$task_sandbox"
sbx kit inspect ./.sbx/kit --format json
```

Inspect the local v3 kit by its source path. The short `sbx-kit-src:...` name from creation is not a valid inspect argument.
Compare the inspected image reference and contents with the creation output and tracked source.
SBX `0.53.0` cannot use `sbx kit validate --offline` for a v3 source kit. Use native build and artifact inspection; see the [v3 migration guide](https://github.com/docker/sandbox-kit-spec/blob/main/skills/migrate-kit-to-v3/SKILL.md#known-gaps).
Reuse a guest with unchanged configuration and valid readiness evidence. Removal needs separate authority.

## Environment readiness

Record the effective sandbox name, environment files, mount mapping, and absolute guest workdir.
Put execution flags before the environment path:

```text
sbx env exec --name <task-sandbox> .sbx/sbxenv.yaml -- <readiness-command>
```

Verify the harness and required tools, and run the assigned check entry point without manual setup. An installer exit or version alone does not prove readiness.
Verify the guest workspace and Git state against the assignment. For a private clone, confirm the guest owns Git metadata and new objects.
Keep the native shared skill mount read-only. Verify repository skill discovery and links through the native plugin registration; do not deploy over the shared mount.
For offline Chezmoi delivery checks, use an isolated source copy without external archives and lifecycle scripts, separate destination, config, cache, and state, and `CI=1`. Check the targets with `managed` and `cat`, apply to the temporary destination, and check convergence with `diff --recursive`. Never use a live guest or host home for this check.
Static checks do not prove native kit build, guest credentials, or actual signing.

## Private Git and change return

SBX can expose the source read-only at `/run/sandbox/source` and use its objects as a Git alternate. Do not mount host Git metadata or credentials.
Guest changes do not appear in the host worktree. Use the [workspace contract](../../sbx-orchestrator/references/nested-execution.md#workspace-ownership) to return them.
The native host `sandbox-<name>` recovery remote can retrieve guest commits. Keep the guest and its standalone source clone until the changes and logs are recovered and checked.

## Credential and signing readiness

Basic setup does not authorize credentials, signing, or tracker changes. See the [assignment contract](../../worker-handoff/references/assignment.md).
Use native credential bindings for only the required services and domains. Do not put raw tokens or keys in the clone or kit.
A CLI login status can show a proxy placeholder without granting usable model access.
For the explicitly authorized signing pilot, transfer only the assigned signing subkey with native `sbx cp` and import it into the private guest GnuPG directory. Keep the primary private key outside the guest and any key export or passphrase out of logs and prompts.
Verify the signing identity with a scratch signed commit, then verify signing after restart without user input. SSH signing defaults do not prove that the assigned GPG subkey works.
Stop on missing credentials or signing support without changing accounts, model, or signing identity.
