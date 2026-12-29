# SBX multi-agent kit design

This document defines the multi-agent SBX v3 kit layout for this repository on SBX `0.57.0`.
It replaces the retired `docker.io/docker/sbx-kit-codex` reference in [`.sbx/sbxenv.yaml`](../../.sbx/sbxenv.yaml) with a local directory v3 source mixin and built-in agent selector.

This document does not delete any OpenShell scripts or `agent-workflows` skills.
Do not copy human signing keys or `~/.config/github-apps/*.pem` into any worker guest.

Status markers used in this document:

- `[UNVERIFIED]`: Not yet verified on SBX `0.57.0` in this repository.
- Unmarked statements were directly observed during the `2026-12-21` and `2026-12-22` probes recorded below.

## Summary

- [`.sbx/sbxenv.yaml`](../../.sbx/sbxenv.yaml) no longer references `docker.io/docker/sbx-kit-codex` or any `docker.io/` image path.
- [`.sbx/kit/`](../../.sbx/kit/spec.yaml) is a shared **v3 directory mixin** (`schemaVersion: "3"`, `kind: mixin`) that layers the repository toolchain onto multiple agent workloads (`codex`, `claude`, `shell`, and a planned `agy` placeholder).
- Publishing or loading a remote `ghcr.io` OCI kit is currently blocked by host auth and settings (see [Why a local directory mixin is used](#why-a-local-directory-mixin-is-used)).
- `sbx kit validate ./.sbx/kit` (with the local `sbx-kit-builder` sandbox) exits `0` and reports `valid (directory)`.
- `sbx env plan .sbx/sbxenv.yaml --name dotfiles-private-guest` exits `0`.
- `uv run --frozen pytest tests/integration/sandboxes/test_sbx_project_environment.py -q` exits `0` (`10 passed in 0.13s`).

## Multi-agent kit layout

Keeping [`.sbx/kit/`](../../.sbx/kit/spec.yaml) as a `kind: mixin` artifact separates the repository toolchain from the agent workload.
The mixin pre-stages [pins for mise, uv, chezmoi, and Python](../../src/renovate/README.md#sbx-kits) at image build time in a multi-stage [`.sbx/kit/Dockerfile`](../../.sbx/kit/Dockerfile) ending in `FROM scratch`.
`github:gastownhall/beads` was removed from dotfiles' `.sbx/kit/` because repositories that use `beads` can install it in their own kit or compose a separate kit. The dotfiles `.sbx/sbxenv.yaml` composes the shared `beads` kit.
The runtime install hooks in [`.sbx/kit/install.sh`](../../.sbx/kit/install.sh) only install missing OS packages and run `mise trust .mise/config.toml` plus `mise exec -- uv sync --frozen`.
It does not install agent binaries, override `entrypoint`, or inject credentials.

| Agent | Status | Launch path | Notes |
| --- | --- | --- | --- |
| `codex` | Active initial runner | `sbx env create .sbx/sbxenv.yaml --name dotfiles-private-guest` (or `sbx create codex --kit ./.sbx/kit`) | Default `agent:` in [`.sbx/sbxenv.yaml`](../../.sbx/sbxenv.yaml). Built-in kit (`schemaVersion: "3"`, `kind: sandbox`) provisions `codex-cli` and `/home/agent/.codex/auth.json` via stored OAuth credentials. |
| `claude` | Starts with shared mixin; no supported membership login | `sbx create claude --kit ./.sbx/kit` (or local `sbxenv.yaml` override with `agent: claude`) | Verified via `sbx env plan` and `sbx kit inspect docker.io/sbx/claude:latest`. SBX `0.57.0` has no host-side Claude login (see [membership logins in guests](../evals/guest-logins.md)). |
| `shell` | Supported for debugging | `sbx create shell --kit ./.sbx/kit` | Verified via `sbx env plan` and `sbx kit inspect docker.io/sbx/shell:latest`. |
| `agy` | Planned placeholder only | Not enabled yet | Blocked on upstream login, file-binding, and file-copying issues. See [AGY shell boundary](sandbox-isolation.md#agy-shell-boundary). |

### Planned AGY enablement criteria

Do not add `agy` to [`.sbx/sbxenv.yaml`](../../.sbx/sbxenv.yaml) or `.sbx/kit/install.sh` until all of the following pass on the pinned SBX version:

1. Upstream login flow works inside a disposable guest without host credential mounts.
2. Upstream file-binding and file-copying issues are resolved and verified.
3. Host-side `sbx policy log <name> --json` shows fail-closed egress denial for unallowlisted domains during an AGY run.
4. No human signing key or `~/.config/github-apps/*.pem` enters the guest.

## Why a local directory mixin is used

Three empirical findings on this host block publishing or loading a remote `ghcr.io` OCI kit today:

1. **No `ghcr.io` publish scope**: `gh auth status` reports token scopes `'gist', 'read:org', 'repo'`. It does not include `write:packages`.
2. **Host `kit.allowedSources` override**: `sbx settings get kit.allowedSources` returns `["docker.io/","github.com/docker/"]` (an override, not the default). Pulling a remote `ghcr.io/` kit fails until the user updates `kit.allowedSources`.
3. **`sbx kit pack` rejects v3 source kits**: Running `sbx kit pack ./.sbx/kit --output <zip>` exits `1` because `pack` expects a pre-built artifact schema without `dockerfile:` or `capabilities:`.

### Transparency on underlying `docker.io` defaults

[`.sbx/sbxenv.yaml`](../../.sbx/sbxenv.yaml) contains **zero `docker.io/` image references**.
However, on SBX `0.57.0` with default shortcuts:

- Built-in `agent: codex` resolves internally to `docker.io/sbx/codex@sha256:53110f994db3cf51591726d5f3381bc7c0d8d2c456cad4e805aa13280e2c3e05`.
- Built-in `agent: claude` resolves internally to `docker.io/sbx/claude@sha256:95eb7138d386c4e4011c1129b2acf66254d61424c584644412e9aad05dd79c64`.
- Built-in `agent: shell` resolves internally to `docker.io/sbx/shell@sha256:f75a445b85f15e0713b935c684c37b90acfa25569b0c1e095d28a9b6612adbe6`.
- The local `sbx-kit-builder` sandbox uses `docker.io/docker/sbx-kit-builder:1` internally.

To eliminate `docker.io/` completely once `ghcr.io` publishing is authorized, grant `write:packages` (or use CI automation with `packages: write` to publish kits from `main` or separate kit repos), add `ghcr.io/` (or `github.com/mkobit/` for source kits) to `kit.allowedSources`, and configure `kit.shortcuts.codex` and `kit.shortcuts.claude` (or use `ghcr.io/...` refs in `sbxenv.yaml`).

### SBX settings and declarative configuration

CLI introspection (`sbx --help`, `sbx settings --help`, `sbx settings ls --format json`) and Docker Sandboxes documentation show:

- Host-level settings (`kit.allowedSources`, `kit.shortcuts.*`, `kit.allowLocalKits`, `kit.trustedSigners`, etc.) are managed dynamically through the local `sandboxd` daemon via `sbx settings set` / `unset` / `get` / `ls`, **not** via a documented flat user-edited config file.
- `kit.allowedSources` defaults to `["docker.io/", "dhi.io/"]` and is currently overridden on this host to `["docker.io/", "github.com/docker/"]`. Its CLI description explicitly supports prefixes such as `ghcr.io/docker/` or `["*"]`.
- `kit.shortcuts.codex` and `kit.shortcuts.claude` are available and currently empty (default).
- For declarative files owned by `chezmoi`, Docker Sandboxes supports user-level defaults in `~/.sbxenv.yaml` and project-level `.sbx/sbxenv.yaml`. Host-level `sbx settings` overrides must use shell commands (for example, a `chezmoi` `run_onchange_` script invoking `sbx settings set`).

## Security boundary

- No human signing keys (`~/.ssh/id_*`, KeePass GPG backups) are copied into guests by `.sbx/kit/`.
- No `~/.config/github-apps/*.pem` is referenced or copied anywhere in `.sbx/kit/` or `.sbx/sbxenv.yaml`.
- Network policy in [`.sbx/kit/spec.yaml`](../../.sbx/kit/spec.yaml) allows only toolchain domains (`github.com`, `api.github.com`, `*.githubusercontent.com`, `pypi.org`, `files.pythonhosted.org`, `registry.npmjs.org`, `mise.jdx.dev`, plus OS package mirrors during install). Agent API domains stay scoped to each built-in agent workload kit.
- Legacy OpenShell Group A (`sign-commit.py`, `task-checkpoint.py`), Group B (`delivery.py`, `github-askpass`, `github-delivery-profile.py`), Group C (`sidekick.py`, `github-check.py`), and unused pilot/helper scripts (`pilots/chezmoi-skills/run.py`, `pilots/chezmoi-skills/setup.sh`, `agy-openshell-auth-init`, `openshell-doctor`, `openshell-enroll-github-app`) were removed with explicit approval. No `agent-workflows` skills were deleted.
- Repository rulesets `28133808` and `7471743` on `mkobit/dotfiles` stay at `required_approving_review_count: 0` to avoid admin bypass friction. They do not stop an `author` token from merging its own pull request (see [merge approval and merge gate](sandbox-github-app.md#merge-approval-and-merge-gate)).

## Verified vs. unverified matrix

| Capability | Status | Evidence |
| --- | --- | --- |
| `.sbx/sbxenv.yaml` has no `docker.io/` or `sbx-kit-codex` refs | Verified | `test_private_clone_uses_local_mixin_without_docker_io_refs` passed (`pytest` exit `0`). |
| Local v3 source mixin builds and validates via `sbx-kit-builder` | Verified | `sbx kit validate ./.sbx/kit` exited `0` (`sbx-kit-src:spec-95a6e35c734a`, `valid (directory)`). |
| Local v3 source mixin inspection | Verified | `sbx kit inspect ./.sbx/kit` exited `0` (`Kind: mixin`, `Schema: v3`, `Network: 7 allow, 0 deny`, `Commands: 2 install`). |
| `sbx env plan` for `codex`, `claude`, and `shell` with `./kit` | Verified | All three exited `0` (`3 to add · 0 to change · 0 to destroy · 1 needs approval`). |
| Offline kit validation without builder | Known limitation | `sbx kit validate --offline ./.sbx/kit` exited `1` (`v3 source kit and this load path has no kit builder configured`). |
| `sbx kit pack` on v3 source kit | Known limitation | `sbx kit pack ./.sbx/kit --output <zip>` exited `1` (`field dockerfile not found in type spec.SpecFile`). |
| `sbx env create --clone` from a Git worktree | Known limitation | Documented in [sandbox-isolation.md](sandbox-isolation.md); run from a fresh clone. |
| Full `sbx env create` with `codex` + `./kit` mixin from a standalone clone | Verified | Baseline passed on `2026-12-21` (`94.8 s`) and `2026-12-22` (`114.8 s`, `dotfiles-mkobit-probe` from `/tmp/dotfiles-sbx-mkobit-probe`); after build-time pre-staging, `sbx env create .sbx/sbxenv.yaml --name dotfiles-buildtime-probe --force --no-input` exited `0` in `49.701 s` (`49701 ms`) with `39.8 s` in install hooks (down from `97.0 s`). Verified `mise 2026.11.15`, `uv 0.12.10`, `chezmoi v2.74.0`, `python3 3.14.10`, `bd` absent, and `/home/mkobit`, `/home/agent/.ssh`, `/home/agent/.gnupg`, and `/home/agent/.config/github-apps` absent inside the guest. |
| Full `sbx env create` with `claude` + `./kit` mixin and live Claude OAuth | `[UNVERIFIED]` | Blocked on SBX `0.57.0`: it has no host-side Claude login (see [membership logins in guests](../evals/guest-logins.md)), and logins inside guests are not permitted. |
| Publishing and pulling a `ghcr.io` OCI kit artifact | `[UNVERIFIED]` | Blocked by missing `write:packages` scope and `kit.allowedSources` host override. |
| AGY running inside SBX `0.57.0` with `./kit` | `[UNVERIFIED]` | Blocked on upstream AGY login, file-binding, and file-copying issues. |

## Verification commands and exit codes

All commands below ran on `2026-12-21` in the `swarm-sbx-kit-7e013e12` worktree with `sbx version v0.57.0 9d19048e5ee8fb0caeefbb564ec858260a6ce6dc (build 49778848696.1)`.

| Command | Exit code | Key output |
| --- | --- | --- |
| `sbx --version` | `0` | `sbx version v0.57.0 9d19048e5ee8fb0caeefbb564ec858260a6ce6dc (build 49778848696.1)` |
| `sbx kit builder status` | `0` | `sbx-kit-builder (stopped)`, `Builder kit: docker.io/docker/sbx-kit-builder:1`, `Kit registry: 127.0.0.1:5411 — reachable` |
| `sbx settings get kit.allowedSources` | `0` | `["docker.io/","github.com/docker/"]` |
| `gh auth status` | `0` | Logged in as `mkobit`; scopes `'gist', 'read:org', 'repo'` (no `write:packages`) |
| `sbx kit inspect docker.io/sbx/codex:latest --format yaml` | `0` | `schemaVersion: "3"`, `kind: sandbox`, `name: codex` |
| `sbx kit inspect docker.io/sbx/claude:latest --format yaml` | `0` | `schemaVersion: "3"`, `kind: sandbox`, `name: claude` |
| `sbx kit inspect docker.io/sbx/shell:latest --format yaml` | `0` | `schemaVersion: "3"`, `kind: sandbox`, `name: shell` |
| `sbx env plan <scratch>/sbxenv-codex.yaml --name dotfiles-codex-probe` | `0` | `agent: codex`, `clone: true`, `3 to add · 0 to change · 0 to destroy · 1 needs approval` |
| `sbx env plan <scratch>/sbxenv-claude.yaml --name dotfiles-claude-probe` | `0` | `agent: claude`, `clone: true`, `3 to add · 0 to change · 0 to destroy · 1 needs approval` |
| `sbx env plan <scratch>/sbxenv-shell.yaml --name dotfiles-shell-probe` | `0` | `agent: shell`, `clone: true`, `3 to add · 0 to change · 0 to destroy · 1 needs approval` |
| `sbx kit pack ./.sbx/kit --output <scratch>/dotfiles-kit.zip` | `1` | `invalid spec.yaml: field dockerfile not found in type spec.SpecFile; field capabilities not found in type spec.SpecFile` |
| `uv run --frozen pytest tests/integration/sandboxes/test_sbx_project_environment.py -q` | `0` | `10 passed in 0.13s` |
| `sbx kit validate ./.sbx/kit` | `0` | `✓ ./.sbx/kit — built (1s) sbx-kit-src:spec-678f1bd39819`, `✓ ./.sbx/kit — valid (directory)` |
| `sbx kit inspect ./.sbx/kit` | `0` | `cached`, `Kind: mixin`, `Schema: v3`, `Network: 7 allow, 0 deny`, `Commands: 2 install, 0 startup, 0 init files` |
| `sbx env plan .sbx/sbxenv.yaml --name dotfiles-private-guest` | `0` | `agent: codex`, `clone: true`, `KITS: + .../.sbx/kit`, `3 to add · 0 to change · 0 to destroy · 1 needs approval` |
| `sbx kit validate --offline ./.sbx/kit` | `1` | `error: kit ./.sbx/kit is a v3 source kit and this load path has no kit builder configured; artifact validation failed` |

## Standalone clone verification (2026-12-22)

A fresh standalone clone probe ran from `/tmp/dotfiles-sbx-mkobit-probe` with `sbx env create .sbx/sbxenv.yaml --name dotfiles-mkobit-probe --force --no-input` (`ELAPSED_MS=114764`, `114.8 s`):

- **Why `/home/mkobit` appeared earlier**: Inside `dotfiles-mkobit-probe`, `ls -la /home` returned only `_apt` and `agent`; `/home/mkobit` returned `No such file or directory`. SBX mirrors the host workspace path as the guest working directory (`PWD=/tmp/dotfiles-sbx-mkobit-probe`) and mounts the source repo read-only at `/run/sandbox/source`. A prior clone placed under `/home/mkobit/...` caused that directory path prefix to exist inside the guest for the mirrored workspace path.
- **Sensitive host paths**: `/home/agent/.ssh`, `/home/agent/.gnupg`, and `/home/agent/.config/github-apps` all returned `No such file or directory`.
- **Verified tool versions (baseline before build-time pre-staging)**: `codex-cli 0.179.0`, `mise 2026.11.15`, `chezmoi v2.74.0`, `uv 0.12.10`, `Python 3.14.10`, and `bd 1.3.2`.
- **Install hook timing breakdown (baseline)**:
  - `Install system package prerequisites (kit=kit, user=0)`: `24.0 s`.
  - `Install the pinned project tools and frozen dependencies (kit=kit, user=1000)`: `73.0 s`.
  - Total install hook time: `97.0 s` of `114.8 s` (`84.5%` of sandbox creation).
- **Cleanup**: `sbx rm --force dotfiles-mkobit-probe` and `rm -rf /tmp/dotfiles-sbx-mkobit-probe` exited `0`.

### 2026-12-22 standalone-clone timing probe (build-time tool pre-staging)

After moving `mise@2026.11.15`, `uv 0.12.10`, `chezmoi 2.74.0`, and `python 3.14.10` into the multi-stage [`.sbx/kit/Dockerfile`](../../.sbx/kit/Dockerfile) (and removing `github:gastownhall/beads`), `sbx kit validate ./.sbx/kit` validated the kit image as `sbx-kit-src:spec-95a6e35c734a`.

Running `sbx env create .sbx/sbxenv.yaml --name dotfiles-buildtime-probe --force --no-input` from a standalone clone with the cached `sbx-kit-src:spec-95a6e35c734a` kit image measured:

| Metric | Before (runtime tool install) | After (build-time pre-staging) | Change |
| --- | --- | --- | --- |
| Total `sbx env create` elapsed | `114.8 s` | `49.7 s` (`49701 ms`) | `-65.1 s` (`-56.7%`) |
| Combined install hooks | `97.0 s` | `39.8 s` (`78 ms` + `59 ms` + `15.1 s` + `24.6 s`) | `-57.2 s` (`-59.0%`) |

Install hook breakdown on `sbx-kit-src:spec-95a6e35c734a`:

- Derive stable `/etc/machine-id` (`kit=codex, user=0`): `78 ms`
- Seed Codex config/auth (`kit=codex, user=agent`): `59 ms`
- Install system package prerequisites (`kit=kit, user=0`): `15.1 s`
- Install pinned project tools and frozen dependencies (`kit=kit, user=1000`): `24.6 s`

Guest tool and isolation verification in `dotfiles-buildtime-probe` (removed after probe):

- Tools present: `mise 2026.11.15 linux-x64 (2026-11-29)`, `uv 0.12.10 (x86_64-unknown-linux-gnu)`, `chezmoi v2.74.0`, `Python 3.14.10`, `git 2.47.3`, `gh 2.108.0 (2026-12-18)`, `gpg 2.4.7` (libgcrypt `1.11.0`).
- `bd` absent (`BD_ABSENT` confirmed).
- Isolation confirmed: `~/.config/github-apps` absent, `gpg --list-secret-keys` empty, `~/.ssh` absent.

## OpenShell 0.1.12 vs. SBX 0.57.0 (declarative bar)

Our bar treats declarative schema files as acceptable and treats custom orchestration scripts and custom skills as an antipattern.

| Metric | OpenShell (`0.1.12`) | SBX (`0.57.0`) |
| --- | --- | --- |
| Declarative files in repo | `608` lines (`Dockerfile`, `Dockerfile.rego`, `sandbox-chezmoi.toml`, 4 YAML policies, 2 provider profiles, `microvm-gateway.toml.tmpl`) | `58` lines (`.sbx/sbxenv.yaml`, `.sbx/kit/spec.yaml`, `.sbx/kit/Dockerfile`, `settings.toml`) |
| Custom scripts in repo | `79` lines remaining (`.mise/tasks/openshell/check` `8`, `.mise/tasks/openshell/smoke-test` `22`, `run_onchange_after_openshell_image.sh.tmpl` `49`), down from `2,184` lines before retiring legacy relays, wrappers, and pilot scripts. | `162` lines total (`.sbx/kit/install.sh` `55`, `005_sbx/run_after_01_restart-daemon.py.tmpl` `66`, `005_sbx/run_after_02_setup-settings.sh.tmpl` `41`). |
| Native egress policy | Stronger: L7 host, port, path, and HTTP method allowlists (`openshell policy lint` passes offline). | Domain-only allowlists (`com.docker.sandbox/network-policy@1`). |
| Post-teardown egress logs | Missing: `openshell logs <name> --source sandbox` returns `sandbox not found` after delete. `ocsf_json_enabled` is unset globally; no built-in post-delete log store is configured. | Present: `sbx policy log <name> --json` persists after `sbx rm --force` with query strings redacted. |
| Native Codex auth | Requires `auth.json` synthesis because `codex login --with-access-token` rejects non-JWT placeholders. | Built-in `codex` kit seeds auth from stored OAuth credentials with zero scripts. |
| PTY / AGY shell | Fails: `/dev/pts` returns `Permission denied` (`OSError: out of pty devices`). | Works: `pty.openpty()` succeeds. |
| Custom skills burden | `exact_openshell-sandboxes` plus shared workflow skills. | `exact_sbx-sandboxes` plus `exact_sbx-orchestrator` and shared workflow skills. |

## Tracked follow-ups

1. **Move install/startup hooks to build time**: Completed for `mise`, `uv`, `chezmoi`, and `python` in [`.sbx/kit/Dockerfile`](../../.sbx/kit/Dockerfile) (`114.8 s` -> `49.7 s`). OS package prerequisites and `uv sync --frozen` remain in `.sbx/kit/install.sh` (`39.8 s` when it installed all packages).
2. **Decide `mkobit/dotfiles` ruleset review count**: Resolved — rulesets `28133808` and `7471743` stay at `required_approving_review_count: 0` (see [Security boundary](#security-boundary)).
