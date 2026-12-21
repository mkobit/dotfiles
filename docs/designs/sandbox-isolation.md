# Sandbox isolation design

This document defines the canonical isolation design, requirements, empirical comparison, inventory, and verification plan for autonomous coding agent sandboxes in this repository.
It covers both NVIDIA OpenShell (`0.1.12`) and Docker Sandboxes / SBX (`0.56.0`).
Runtime-specific rollout history and operator guides remain in the [OpenShell rollout plan](openshell-setup.md), the [OpenShell files README](../../src/openshell/README.md), and the [SBX environment README](../../.sbx/README.md).

Use built-in OpenShell and SBX features before adding any custom workaround.

Status markers used in this document:

- `[⚠️ UNVERIFIED]`: Not yet verified on the pinned runtime version (`OpenShell 0.1.12` or `SBX 0.56.0`).
- `[⏳ ACK]`: Known limitation or open question awaiting a user decision.
- Unmarked statements are directly observed in this repository or its recorded probes.

## Problem and threat model

Autonomous coding agents execute arbitrary shell commands, edit files, and call network services.
If an agent fails, follows an indirect prompt injection (from issues, pull requests, fetched docs, or MCP responses), or uses a compromised tool/plugin, it can read host files, steal credentials, exfiltrate source code, or modify unrelated repositories.

This design targets four isolation properties (enforced only once verified in the rollout plan):

- **Host isolation**: Guests cannot read host worktrees, primary private keys, agent sockets, or raw host credentials.
- **Strict egress allowlisting**: Guests have no unrestricted internet access. Only explicit endpoints required for the task are reachable. Network failures must fail closed (drop traffic, never fall back to host networking).
- **Observability**: Host operators can inspect guest diffs, commands, logs, and egress denials from the host without trusting guest self-reports. Egress-denial logs must persist on the host after ephemeral teardown.
- **Ephemeral lifecycle**: Sandboxes are disposable. No long-lived guest state is required between tasks.

## Requirements

### Functional requirements

- **Ephemeral lifecycle**: Start one disposable sandbox per task from a reviewed repository revision and remove it after the task ends.
- **Autonomous agent execution**: Run Codex and Antigravity CLI (AGY) without interactive approval prompts inside the sandbox.
- **Direct guest commit signing**: Sign commits inside the guest with a dedicated, passphrase-free signing-only subkey. Do not use a host-side signing relay. See [Guest signing key boundary](#guest-signing-key-boundary).
- **Optional direct GitHub access**: When a task is authorized, let the guest read repositories, push, open pull requests, and merge on GitHub using a short-lived, fine-grained GitHub personal access token (PAT) scoped to named repositories. Protect branches with GitHub rulesets that enforce non-author review approval, disallow bypass actors (including the PAT owner), require passing CI checks, and block self-merging agent-authored pull requests.
- **Fast tool, skill, and plugin ingestion**: Add, evaluate, or remove CLI tools, skills, and agent plugins (such as the Agent Plugins 1.1 specification, which packages reusable skills, hooks, and MCP configs) behind a review/pinning gate so future sandbox runs use them immediately.
- **Observability**: Inspect guest diffs, commands, and egress denials from the host. In-guest commands are convenience only and are not a trusted audit source.
- **Deferred — future agent-to-agent coordination**: Future message passing, message boards, or shared whiteboards will sit behind one allowlisted endpoint on top of the isolation boundary. This document does not implement that endpoint. Any future endpoint must enforce per-task scoping, message authentication, rate/size limits, and treat peer messages as untrusted input.

### Soft non-functional requirements

1. Keep custom scripts at zero or minimal count.
2. Keep personal development skills in chezmoi (this dotfile repository) at a minimal count.
3. Minimize custom runtime options. Prefer native OpenShell and SBX defaults.

## OpenShell and SBX comparison

Version pins verified in this repository:

- OpenShell: `0.1.12` ([`openshell.toml`](../../src/chezmoi/.chezmoidata/bin/openshell.toml))
- SBX: `0.56.0` ([`sbx.toml`](../../src/chezmoi/.chezmoidata/bin/sbx.toml))
- Codex: `0.177.4` ([`codex.toml`](../../src/chezmoi/.chezmoidata/bin/codex.toml))
- Host `mise`: `v2026.11.14`, Python `3.14.10` ([`mise.toml`](../../src/chezmoi/.chezmoidata/bin/mise.toml))

### Capability matrix

| Capability | OpenShell (`0.1.12`) | SBX (`0.56.0`) |
| --- | --- | --- |
| Guest isolation model | MicroVM gateway (`openshell-microvm`) with Landlock `hard_requirement` filesystem policies | Private-clone sandbox (`clone: true`) defined by [`sbxenv.yaml`](../../.sbx/sbxenv.yaml) and v3 mixin kit (composable install/policy layer) in [`spec.yaml`](../../.sbx/kit/spec.yaml) |
| Egress control | Per-policy host, port, path, HTTP method, and binary path allowlists (`enforcement: enforce`) | Domain-only allowlists at install and runtime via `com.docker.sandbox/network-policy@1`; broader than path/method rules (for example, `github.com` permits access to all public GitHub repos unless restricted by PAT scope) |
| Credential injection | Gateway providers inject placeholder env vars and bearer headers ([`codex-dispatch.json`](../../src/openshell/provider-profiles/codex-dispatch.json), [`agy-dispatch.json`](../../src/openshell/provider-profiles/agy-dispatch.json)) | Native SBX service-secret bindings (host-configured secret injection into named services; token scope must restrict repository access) |
| Codex auth friction | `codex login --with-access-token` rejects non-JWT placeholders; `auth.json` synthesis in [`run.py:55`](../../src/openshell/pilots/chezmoi-skills/run.py#L55) is still needed | Uses pinned `docker.io/docker/sbx-kit-codex` workload digest; end-to-end auth flow is `[⚠️ UNVERIFIED]` |
| Guest writable Codex state | `/sandbox/.codex-dispatch` is created in [`Dockerfile`](../../src/openshell/images/shared/Dockerfile) without hardcoding `ENV CODEX_HOME`; only [`task.yaml`](../../src/openshell/policies/chezmoi-skills/task.yaml) grants `read_write` (untrusted guest zone) | Managed by the `sbx-kit-codex` workload image |
| AGY shell execution | Fails opening `/dev/ptmx` inside OpenShell (see [AGY shell boundary](#agy-shell-boundary)) | `[⚠️ UNVERIFIED]` |
| Guest commit signing | `[⚠️ UNVERIFIED]` | Documented GPG `sec#` (offline primary key, exported subkey secret only) Ed25519 subkey procedure copied via `sbx cp` ([`.sbx/README.md`](../../.sbx/README.md#prepare-a-dedicated-gpg-signing-subkey-from-keepass)); automated run is `[⚠️ UNVERIFIED]` |
| Git worktree launch | Uses explicit repo clones or source snapshots | `sbx env plan` passes from a worktree; `sbx env create` from a worktree is `[⚠️ UNVERIFIED]` (rejected on `0.53.0`) |
| Offline kit validation | Not applicable (Dockerfile + YAML policies) | `sbx kit validate --offline ./.sbx/kit` fails on `0.56.0` |
| Cold-start latency | `1m25s` measured for the `2.83 GB` local image | `[⚠️ UNVERIFIED]` (not measured) |
| Host change inspection | `openshell -g openshell-microvm sandbox list` and `journalctl --user -u openshell-microvm.service`; in-guest `sandbox exec --no-tty <name> -- git status / git diff` is untrusted convenience only | `sbx diagnose --format json` and host recovery remote `sandbox-<name>` (fetch into a clean host repo with `core.hooksPath=/dev/null`); in-guest `sbx env exec -- git status / git diff` is untrusted convenience only |
| Native egress-denial logs | `[⚠️ UNVERIFIED]` | `[⚠️ UNVERIFIED]` |

### Empirical probes (2026-12-20)

OpenShell probes:

- **Codex `login --with-access-token` with OpenShell placeholder**: Failed (`EXIT=1`, `failed to decode agent identity JWT: invalid agent identity JWT format`). OpenShell injects a non-JWT placeholder env var and substitutes the real bearer token in the gateway proxy. Codex `v0.177.4` validates the access token as a JWT during login. [`run.py:44-55`](../../src/openshell/pilots/chezmoi-skills/run.py#L44-L55) works around this by writing `CODEX_HOME/auth.json` with an unsigned `alg: "none"` placeholder `id_token`, the gateway placeholder `access_token`, `"refresh_token": "unused"`, and `account_id`.
- **`CODEX_HOME=/sandbox/.codex-dispatch` policy writability**: `ENV CODEX_HOME=/sandbox/.codex-dispatch` was removed from [`Dockerfile`](../../src/openshell/images/shared/Dockerfile) because it broke `agent-plugin-bridge.sh` during image build (`/sandbox/.codex-dispatch` does not exist until after `chezmoi apply`) and hardcoded dispatch-specific state into the shared image. Only [`task.yaml`](../../src/openshell/policies/chezmoi-skills/task.yaml) grants `read_write` to `/sandbox/.codex-dispatch`. [`github-read-only.yaml`](../../src/openshell/policies/dotfiles/github-read-only.yaml), [`github-push.yaml`](../../src/openshell/policies/dotfiles/github-push.yaml), and [`agy.yaml`](../../src/openshell/policies/agents/agy.yaml) do not grant `read_write` to `/sandbox/.codex-dispatch` (`agy.yaml` keeps `/sandbox` read-only except `/sandbox/.gemini`). Any policy that runs Codex must include `/sandbox/.codex-dispatch` in `filesystem_policy.read_write`.
- **OpenShell cold start**: Measured `1m25s` for the `2.83 GB` local image.

SBX probes:

- **SBX `0.56.0` offline validation**: `sbx kit validate --offline ./.sbx/kit` fails on `v0.56.0` (`v3 source kit and this load path has no kit builder configured`).
- **SBX `0.56.0` worktree source**: `sbx env plan .sbx/sbxenv.yaml --name sbx-probe-056` succeeded from a Git worktree. `sbx env create` from a worktree remains `[⚠️ UNVERIFIED]` because `0.53.0` also passed `plan` before rejecting `create`.
- **SBX cold start**: `[⚠️ UNVERIFIED]` (not measured).

### Guest signing key boundary

- **Selection rule**: Use a dedicated, passphrase-free signing-only subkey inside the ephemeral guest (`sec#` GPG Ed25519 subkey per [`.sbx/README.md`](../../.sbx/README.md#prepare-a-dedicated-gpg-signing-subkey-from-keepass), where `sec#` means only the subkey secret is exported and the primary secret key stays offline, or a dedicated SSH signing key). Never use the primary key or a normal workstation key. Do not fall back to a host-side signing relay.
- **Exposure and lifecycle controls**:
  - A passphrase-free private key inside a writable guest can be read and exfiltrated over any bidirectional allowlisted endpoint (for example, an inference payload or PR body).
  - Bind the guest signing key to short-lived expiry with revocation/rotation on teardown or suspected compromise.
  - Exclude key files from workspace mounts, shell history, and diagnostic bundles (`sbx diagnose`, `journalctl`).
- **Failure modes**:
  - Expired or revoked subkey (must fail fast in preflight).
  - Unexpected passphrase prompt in headless runs (use `--batch --pinentry-mode error` for GPG subkeys).
  - Key leakage into Git state or logs (copy only via native transfer outside the workspace; never log key contents).
- **Status**: `[⚠️ UNVERIFIED]` on OpenShell. Documented procedure exists for SBX in [`.sbx/README.md`](../../.sbx/README.md), not yet end-to-end verified in an automated guest run.
- `[⏳ ACK]` **Signing identity principal**: Confirm whether the guest signing subkey attaches to a separate bot/agent GitHub account (recommended to prevent forging commits as the human primary account) or to the human account.

### AGY shell boundary

- **Known failure**: Autonomous AGY shell commands failed opening `/dev/ptmx` inside OpenShell (see [OpenShell rollout plan, section 4](openshell-setup.md#4-verify-skills-and-subagents-in-coding-tasks)).
- **Fallback**: Use AGY native file tools, or run shell-dependent autonomous tasks in Codex or SBX until OpenShell terminal access for AGY is verified (`[⏳ ACK]`). Do not run arbitrary guest-edited build or test scripts directly on the host; inspect guest diffs on the host only with read-only Git commands (`core.hooksPath=/dev/null` and symlink checks).

### Open unknowns

- `[⚠️ UNVERIFIED]` **Auth token rotation and expiry**: Short-lived provider token renewal and fail-closed abort behavior during long autonomous OpenShell and SBX runs.
- `[⚠️ UNVERIFIED]` **Native egress-denial log inspection**: Exact host-side commands, formats, and log-redaction guarantees to inspect blocked outbound traffic in both OpenShell and SBX after teardown.
- `[⚠️ UNVERIFIED]` **SBX `env create` from a Git worktree**: Must be tested on `0.56.0` before removing the standalone-clone rule in [`.sbx/README.md`](../../.sbx/README.md).
- `[⚠️ UNVERIFIED]` **Stale `.sbx/` tool pins**: [`.sbx/kit/install.sh`](../../.sbx/kit/install.sh) pins `mise@2026.10.18` and `python = "3.14.7"`, behind host [`mise.toml`](../../src/chezmoi/.chezmoidata/bin/mise.toml) and [global tools](../../src/chezmoi/.chezmoidata/mise_global_tools.toml) (`v2026.11.14`, `python = "3.14.10"`). Confirm whether `.sbx/kit/install.sh` should track chezmoi pins or update independently.
- `[⚠️ UNVERIFIED]` **Agent Plugins 1.1 runtime format**: Confirm whether existing chezmoi/image builds are actually a bottleneck (vs. `1m25s` OpenShell cold start) before building dynamic plugin reload.
- `[⚠️ UNVERIFIED]` **Zero-network task path**: Confirm whether zero-network tasks remain required once `sidekick.py` is retired, and how native OpenShell/SBX policies express zero egress.
- `[⏳ ACK]` **OpenShell AGY `/dev/ptmx` terminal access**: Pending decision on whether routine AGY tasks require guest shell access or stay on native file tools.

## Script and skill inventory

No scripts or skills are deleted by this document. Classifications guide cleanup once one primary runtime is selected.

### OpenShell scripts

| Path | Role | Classification |
| --- | --- | --- |
| `src/openshell/tools/sign-commit.py` | Routes guest Git signing requests to a host key via the `GUEST_SIGNER` wrapper | **Retire** in favor of direct guest-side signing (no host-side signing relay) |
| `src/openshell/tools/sidekick.py` | Zero-network source snapshot launcher and collector | **Retire** once zero-network requirements and native guest clones are confirmed |
| `src/openshell/tools/github-check.py` | Disposable read-only GitHub checkout helper | **Replace or retire** once native `openshell sandbox create` with `github-read-only.yaml` is verified |
| `src/openshell/tools/github-delivery-profile.py` | Renders per-repo GitHub provider profile JSON | **Keep or replace** with native gateway provider configuration if practical |
| `src/openshell/tools/task-checkpoint.py` | Validates host task and progress checkpoint JSON | **Retire** (custom state-coordination tooling; not dependent on GitHub delivery) |
| `src/openshell/guest/github-delivery/delivery.py` | Guest Git and Beads (`bd`, the issue tracker CLI) delivery runner | **Retire** in favor of native `git`, `gh`, and `bd` under scoped policy |
| `src/openshell/guest/github-delivery/github-askpass` | Supplies OpenShell placeholder to Git over HTTPS (`149` bytes) | **Keep** (minimal helper) |
| `src/openshell/pilots/chezmoi-skills/run.py` | Pilot launcher including `auth.json` synthesis ([`run.py:55`](../../src/openshell/pilots/chezmoi-skills/run.py#L55)) | **Keep as reference** until OpenShell supports native Codex auth injection |
| `src/openshell/pilots/chezmoi-skills/setup.sh` | Pilot tool setup script | **Keep with pilot** |

### SBX artifacts

| Path | Role | Classification |
| --- | --- | --- |
| [`.sbx/sbxenv.yaml`](../../.sbx/sbxenv.yaml) | Private-clone environment pinning `sbx-kit-codex` and `./kit` | **Keep** while SBX is evaluated |
| [`.sbx/kit/spec.yaml`](../../.sbx/kit/spec.yaml) | v3 mixin defining domain allowlists and install lifecycle hooks | **Keep** while SBX is evaluated |
| [`.sbx/kit/Dockerfile`](../../.sbx/kit/Dockerfile) | Packages `install.sh` inside the kit image (`FROM scratch`) | **Keep** while SBX is evaluated |
| [`.sbx/kit/install.sh`](../../.sbx/kit/install.sh) | Installs system packages, `mise`, pinned tools, and frozen `uv` deps | **Update pins** or align with host [`mise.toml`](../../src/chezmoi/.chezmoidata/bin/mise.toml) and [global tools](../../src/chezmoi/.chezmoidata/mise_global_tools.toml) |
| [`.sbx/pilot-checklist.md`](../../.sbx/pilot-checklist.md) | Manual host checklist for signing-subkey and tracker inputs | **Keep** as manual preflight reference |

### Personal sandbox skills

All 9 skills under `src/chezmoi/dot_local/share/agent-plugins/marketplace/exact_plugins/exact_agent-workflows/exact_skills/` (chezmoi uses `dot_` and `exact_` prefixes to manage target paths and exact directory contents):

| Skill directory | Role | Classification |
| --- | --- | --- |
| `exact_openshell-sandboxes` | OpenShell runtime reference and workflow | **Keep** as single OpenShell runtime reference (remove host-signer defaults) |
| `exact_sbx-sandboxes` | SBX runtime reference and workflow | **Keep** as single SBX runtime reference |
| `exact_sbx-orchestrator` | Orchestrate delegated coding tasks in SBX | **Merge candidate** once one primary runtime is selected |
| `exact_worker-handoff` | Start or return a sandbox task assignment | **Merge candidate** once one primary runtime is selected |
| `exact_repo-bootstrap` | Prepare a repository and verify guest readiness | **Merge candidate** once one primary runtime is selected |
| `exact_architect-scoping` | Scope a sandbox work unit and assess readiness | **Merge candidate** once one primary runtime is selected |
| `exact_delegating-tasks` | Delegate work via available host or guest mechanism | **Keep** |
| `exact_feedback-loop` | Capture and apply behavior improvements/evals | **Keep** (host and guest) |
| `exact_write-agent-context` | Author or review skills and agent instructions | **Keep** (host and guest) |

## Verification and rollout plan

1. **Prove egress deny, observability, and pick one primary runtime.** Update [`github-read-only.yaml`](../../src/openshell/policies/dotfiles/github-read-only.yaml) and [`github-push.yaml`](../../src/openshell/policies/dotfiles/github-push.yaml) to grant `read_write` to `/sandbox/.codex-dispatch` before testing Codex on OpenShell. Run a disposable probe on both OpenShell `0.1.12` and SBX `0.56.0` that attempts an unallowlisted outbound HTTPS request, verifies fail-closed blocking, and captures persistent host-side denial logs. Also test `sbx env create` from a Git worktree on `0.56.0`. Select one primary runtime using pass/fail gates: (a) verifiable host-side egress-denial logs, (b) direct guest commit signing, (c) reliable worktree or clone launch, and (d) AGY/Codex execution viability. Archive or retire the non-selected runtime's wrappers and runtime skill after selection.
2. **Prove direct guest commit signing.** Decide the signing identity principal (`[⏳ ACK]` above). Import a dedicated, passphrase-free signing-only subkey (short-lived GPG `sec#` Ed25519 or dedicated SSH key) via native transfer outside the workspace into a fresh guest, create a signed commit (using `--batch --pinentry-mode error` for GPG subkeys), verify the signature on the host with safe Git config, and confirm the key never enters Git state, history, or diagnostic logs.
3. **Prove scoped GitHub delivery and retire legacy relays.** Run one end-to-end task in a repository protected by GitHub rulesets (non-author approval, no bypass actors, required CI checks) using a short-lived fine-grained PAT so the guest pushes, opens a PR, and (when authorized) merges directly. Retire `sign-commit.py`, `delivery.py`, and `task-checkpoint.py`; retire `sidekick.py` once zero-network requirements are settled.
4. **Deferred: plugin reload and coordination endpoint.** Only after steps 1–3 pass, evaluate whether Agent Plugins 1.1 requires dynamic loading beyond existing image builds. When agent-to-agent coordination is needed, add one allowlisted, authenticated, per-task-scoped endpoint on top of the verified isolation boundary.
