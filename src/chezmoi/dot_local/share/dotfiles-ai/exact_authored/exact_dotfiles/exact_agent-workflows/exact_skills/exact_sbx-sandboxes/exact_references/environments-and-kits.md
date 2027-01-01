# Environments and kits

Consuming repositories own their tracked `sbxenv.yaml`, kits, tools, and checks.

## Environment discovery and composition

SBX `0.57.0` supports three configuration layers:

1. User defaults in `~/.sbxenv.yaml` (discovered automatically only when `sbx env` runs with no `PATH` argument).
2. Repository environment in `./sbxenv.yaml`. SBX does not discover `.sbx/sbxenv.yaml` or a file in a parent directory.
3. Composed v3 `kind: mixin` kits listed in `kits:` (for example base, capability, and project mixins).

With no `PATH`, `sbx env` merges `~/.sbxenv.yaml` before `./sbxenv.yaml`.
Explicit `PATH` arguments skip `~/.sbxenv.yaml` and deep-merge in order: later files override earlier values, `entrypoint` and `cmd` replace earlier arrays, and other lists such as `kits` concatenate.
`~/.sbx/sbxenv.yaml` and `~/.config/sbx/sbxenv.yaml` are not auto-discovered; pass them explicitly if used.

Declare `args:` in `sbxenv.yaml` and reference `${{ env.args.<name> }}`, `${{ env.projectDir }}`, or `${{ env.fileDir }}`.
Supply values with `--env-arg name=value` or `--env-args-file`.
See the [starter template](../templates/sbxenv.yaml) for a parameterized single-file manifest.
Pass the same `--name <name>` to every `sbx env` command addressing a parallel sandbox.

## Workspace mode and boundaries

- `workspace.clone: false` directly mounts the host checkout. Pair it with dedicated Git worktrees for parallel sandboxes without file collisions.
- `workspace.clone: true` creates a private guest clone. On SBX `0.57.0`, `--clone` fails from a Git worktree; run from a fresh clone and keep that clone until guest commits are recovered via the `sandbox-<name>` remote.
- Both modes let the guest read every file in the workspace directory, including untracked and ignored files such as `.env`. Private clones mount it at `/run/sandbox/source`.
- Do not track `secrets`, `bindings`, `registries`, `additionalWorkspaces`, or local-command MCP servers in repository environment files.
- Declare only `sandbox:` ports in `ports:` and omit `host:` so SBX allocates dynamic host ports without conflicts.

## Network access

The global policy is `deny-all`, and `chezmoi apply` removes every global network rule that chezmoi data does not declare, including saved global approvals.
A guest can reach only the hosts that its kits declare or that a `--sandbox` rule allows.

- Built-in `codex` and `claude` kits declare their own model hosts. `claude` does not declare GitHub, and `shell` declares no hosts.
- Declare hosts in the `com.docker.sandbox/network-policy@1` capability of a kit. Put hosts that only installation needs in `install`.
- An `apt-get update` in an `install` hook needs `deb.debian.org`, `security.debian.org`, and `dhi.io`.
- Do not add a `deny **` rule. A deny rule overrides kit allow rules.

Run `sbx policy ls <sandbox> --source kit --wide` to see kit rules and `sbx policy log <sandbox> --json` to see blocked hosts.

## v3 mixins and readiness

Separate the built-in agent workload (`codex`, `claude`, `shell`) from repository toolchain mixins (`schemaVersion: "3"`, `kind: mixin` in `.sbx/kit/spec.yaml`).
Pre-stage immutable tools in `.sbx/kit/Dockerfile` (`FROM scratch`) and keep `.sbx/kit/install.sh` to fast runtime setup.
Because `FROM scratch` mixins do not inherit an OS base image, native OS `apt` libraries require a runtime install hook or vendored shared libraries.

Run `sbx env plan .sbx/sbxenv.yaml` before creation.
Validate and inspect local v3 source kits by their source path, not by the generated `sbx-kit-src:...` tag:

```sh
sbx kit validate ./.sbx/kit
sbx kit inspect ./.sbx/kit --format json
```

On SBX `0.57.0`, `sbx kit validate --offline` and `sbx kit pack` reject v3 source kits; use the kit builder via `sbx kit validate ./.sbx/kit`.

Verify readiness by running the assigned check entry point inside the guest without manual setup; an installer exit code or `--version` output alone does not prove readiness.
If readiness requires manual steps, fix the kit in scope or stop and report the defect.
Keep native shared skill mounts read-only.

## Agent status

`codex`, `claude`, and `shell` work with shared `./kit` mixins.
For Antigravity CLI, use `~/.sbxenv.yaml` with `--env-arg agent=agy`. Docker's own `antigravity` kits have no host login.
If a task explicitly uses a Git-hosted kit, inspect `sbx settings get kit.allowedSources` first and require confirmation before updating it; the setting replaces the full list, so preserve existing approved entries.
