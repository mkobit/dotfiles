# Sandbox isolation design

This document defines the canonical isolation design, requirements, empirical comparison, inventory, and verification plan for autonomous coding agent sandboxes in this repository.
It covers both NVIDIA OpenShell (`0.1.12`) and Docker Sandboxes / SBX (`0.57.0`).
Runtime-specific rollout history and operator guides remain in the [OpenShell rollout plan](openshell-setup.md), the [OpenShell files README](../../src/openshell/README.md), and the [SBX environment README](../../.sbx/README.md).

Use built-in OpenShell and SBX features before adding any custom workaround.

Status markers used in this document:

- `[⚠️ UNVERIFIED]`: Not yet verified on the pinned runtime version (`OpenShell 0.1.12` or `SBX 0.57.0`).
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
- **Autonomous agent execution**: Run Codex, Claude (subscription returning for the next year; SBX `0.57.0` includes built-in `claude` and `anthropic` service secret support), and Antigravity CLI (AGY, once upstream login/file-binding issues are fixed) without interactive approval prompts inside the sandbox. Keep SBX kits multi-agent rather than Codex-only.
- **Commit signing and VCS-agnostic provenance**: Do not use a host-side signing relay. Prefer a **GitHub App** with a separate identity from the human account so commits created via the GitHub API or merged/squashed on GitHub receive GitHub-managed signatures (`Verified`) without copying a human private key into worker guests. Treat **authorization and provenance** (originating prompt reference or hash, Beads issue ID, and approval metadata) as VCS-agnostic metadata separate from the Git signature so provenance survives any future move off Git. See [Guest signing key boundary](#guest-signing-key-boundary).
- **Optional direct GitHub access**: When a task is authorized, let the guest read repositories, push, open pull requests, and merge on GitHub using a short-lived [GitHub App installation token](sandbox-github-app.md) scoped to one repository. Protect branches with GitHub rulesets that require pull requests and passing CI checks and have no bypass actors. On `mkobit/dotfiles`, the rulesets intentionally require zero approving reviews (see [merge approval and merge gate](sandbox-github-app.md#merge-approval-and-merge-gate)).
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
- SBX: `0.57.0` ([`sbx.toml`](../../src/chezmoi/.chezmoidata/bin/sbx.toml))
- Codex (host): `0.178.0` ([`codex.toml`](../../src/chezmoi/.chezmoidata/bin/codex.toml)); the built-in SBX `docker.io/sbx/codex:latest` kit image shipped `codex-cli 0.179.0` during the `2026-12-21` probe
- Host `mise`: `v2026.11.15`, Python `3.14.10` ([`mise.toml`](../../src/chezmoi/.chezmoidata/bin/mise.toml) and [global tools](../../src/chezmoi/.chezmoidata/mise_global_tools.toml))

### Capability matrix

| Capability | OpenShell (`0.1.12`) | SBX (`0.57.0`) |
| --- | --- | --- |
| Guest isolation model | MicroVM gateway (`openshell-microvm`) with Landlock `hard_requirement` filesystem policies. Host `/home` returns `Permission denied`; `/home/mkobit`, `/sandbox/.ssh` are absent; `/sandbox/.gnupg` is empty. | Sandbox defined by [`sbxenv.yaml`](../../.sbx/sbxenv.yaml) (`agent: codex`, `clone: true`, `./kit`) and v3 mixin kit (composable install/policy layer) in [`spec.yaml`](../../.sbx/kit/spec.yaml). Without a workspace mount, `/home/mkobit`, `/home/mkobit/.local/share/chezmoi`, `/home/agent/.ssh`, and `/home/agent/.gnupg` are absent. |
| Egress control | Per-policy host, port, path, HTTP method, and binary path allowlists (`enforcement: enforce`). Blocks unallowlisted HTTPS (`curl` exit 7, `git` exit 128) and disallowed GitHub repo paths (HTTP 403). | Domain-only allowlists at install and runtime via `com.docker.sandbox/network-policy@1`. Blocks unallowlisted HTTPS with proxy `HTTP/1.1 403 Forbidden` (`Approval required for example.com:443.`). Broader than path/method rules (for example, `github.com` permits access to all public GitHub repos unless restricted by token scope). |
| Credential injection | Gateway providers inject placeholder env vars and bearer headers ([`codex-dispatch.json`](../../src/openshell/provider-profiles/codex-dispatch.json), [`agy-dispatch.json`](../../src/openshell/provider-profiles/agy-dispatch.json), [`claude-dispatch.json`](../../src/openshell/provider-profiles/claude-dispatch.json)) | Native SBX service-secret bindings and stored OAuth credentials (`OpenAI — using stored OAuth credentials`). Token scope must restrict repository access. |
| Codex auth friction | `codex login --with-access-token` rejects non-JWT placeholders; `auth.json` synthesis (previously in the retired `chezmoi-skills/run.py` pilot) is still needed. No `auth.json` exists by default in `/sandbox/.codex` or `/sandbox/.codex-dispatch`. | Built-in `docker.io/sbx/codex` kit provisions `codex-cli 0.179.0` and `/home/agent/.codex/auth.json` (40 bytes) using stored OAuth credentials. [`sbxenv.yaml`](../../.sbx/sbxenv.yaml) now uses the built-in `codex` selector with `./kit` (no `docker.io` refs). |
| Guest writable Codex state | `/sandbox/.codex-dispatch` is created in [`Dockerfile`](../../src/openshell/images/shared/Dockerfile) without hardcoding `ENV CODEX_HOME`. [`task.yaml`](../../src/openshell/policies/chezmoi-skills/task.yaml), [`github-read-only.yaml`](../../src/openshell/policies/dotfiles/github-read-only.yaml), and [`github-push.yaml`](../../src/openshell/policies/dotfiles/github-push.yaml) now grant `read_write` (verified writable in guest; `pytest tests/integration/test_openshell.py` 41 passed). | Managed by the built-in `codex` kit workload image (`/home/agent/.codex`). |
| AGY / PTY shell execution | Fails opening `/dev/ptmx` inside OpenShell: `/dev/ptmx` exists, `/dev/pts` returns `Permission denied`, and `pty.openpty()` raises `OSError: out of pty devices` (see [AGY shell boundary](#agy-shell-boundary)). | `pty.openpty()` succeeds (`/dev/ptmx -> pts/ptmx`, `PTY=OK`). `agy` is not installed in the stock `docker.io/sbx/codex` kit image. |
| Guest commit signing | `[⚠️ UNVERIFIED]` | Documented GPG `sec#` (offline primary key, exported subkey secret only) Ed25519 subkey procedure copied via `sbx cp` ([`.sbx/README.md`](../../.sbx/README.md#prepare-a-dedicated-gpg-signing-subkey-from-keepass)); automated run is `[⚠️ UNVERIFIED]` |
| Git worktree launch | Uses explicit repo clones or source snapshots | `sbx env plan` passes from a worktree, but `sbx env create --clone` explicitly rejects Git worktrees (exit 1: `--clone is not supported when run from a Git worktree`). Run from a standalone clone or the main repository. |
| Offline kit validation | Not applicable (Dockerfile + YAML policies). `openshell policy lint` passes offline (exit 0) for `github-read-only.yaml`, `github-push.yaml`, and `chezmoi-skills/task.yaml`. | `sbx kit validate --offline ./.sbx/kit` fails on `0.57.0` (`exit 1`, v3 source kit has no kit builder configured). |
| Cold-start latency | `3.58 s` (`ELAPSED_MS=3582`) for cached root disk (`512 MB`, `2026-12-21` probe); `1m25s` measured earlier for the `2.83 GB` local image (`2026-12-20` probe). | `65.2 s` (`ELAPSED_MS=65201`) for `sbx create` with `docker.io/sbx/codex` (`2026-12-21` probe). |
| Host change inspection | `openshell -g openshell-microvm sandbox list` and `journalctl --user -u openshell-microvm.service`; in-guest `sandbox exec --no-tty <name> -- git status / git diff` is untrusted convenience only | `sbx diagnose --format json` and host recovery remote `sandbox-<name>` (fetch into a clean host repo with `core.hooksPath=/dev/null`); in-guest `sbx env exec -- git status / git diff` is untrusted convenience only |
| Native egress-denial logs | Structured `[OCSF ] [ocsf]` events available via `openshell -g openshell-microvm logs <name> --source sandbox` while running (query strings redacted). **Does not persist after teardown** (`sandbox not found`, exit 1); `journalctl --user -u openshell-microvm` logs gateway lifecycle/auth only. | Host-level JSON logs via `sbx policy log <name> --json` (paths and query strings redacted). **Persists after `sbx rm --force`** with identical `allowed` and `blocked` entries (exit 0). |

### Empirical probes (2026-12-20)

These probes ran against the earlier `SBX 0.56.0`, `Codex 0.177.4`, and host `mise v2026.11.14` pins.

OpenShell probes:

- **Codex `login --with-access-token` with OpenShell placeholder**: Failed (`EXIT=1`, `failed to decode agent identity JWT: invalid agent identity JWT format`). OpenShell injects a non-JWT placeholder env var and substitutes the real bearer token in the gateway proxy. Codex `v0.177.4` validates the access token as a JWT during login. The retired `src/openshell/pilots/chezmoi-skills/run.py` pilot worked around this by writing `CODEX_HOME/auth.json` with an unsigned `alg: "none"` placeholder `id_token`, the gateway placeholder `access_token`, `"refresh_token": "unused"`, and `account_id`.
- **`CODEX_HOME=/sandbox/.codex-dispatch` policy writability**: `ENV CODEX_HOME=/sandbox/.codex-dispatch` was removed from [`Dockerfile`](../../src/openshell/images/shared/Dockerfile) because it broke `agent-plugin-bridge.sh` during image build (`/sandbox/.codex-dispatch` does not exist until after `chezmoi apply`) and hardcoded dispatch-specific state into the shared image. On `2026-12-20`, only [`task.yaml`](../../src/openshell/policies/chezmoi-skills/task.yaml) granted `read_write` to `/sandbox/.codex-dispatch`; [`github-read-only.yaml`](../../src/openshell/policies/dotfiles/github-read-only.yaml) and [`github-push.yaml`](../../src/openshell/policies/dotfiles/github-push.yaml) were updated on `2026-12-21` (see below). [`agy.yaml`](../../src/openshell/policies/agents/agy.yaml) still keeps `/sandbox` read-only except `/sandbox/.gemini`. Any policy that runs Codex must include `/sandbox/.codex-dispatch` in `filesystem_policy.read_write`.
- **OpenShell cold start**: Measured `1m25s` for the `2.83 GB` local image.

SBX probes:

- **SBX `0.56.0` offline validation**: `sbx kit validate --offline ./.sbx/kit` failed on `v0.56.0` (`v3 source kit and this load path has no kit builder configured`).
- **SBX `0.56.0` worktree source**: `sbx env plan .sbx/sbxenv.yaml --name sbx-probe-056` succeeded from a Git worktree. `sbx env create` from a worktree was not tested until `2026-12-21`.
- **SBX cold start**: Not measured on `2026-12-20`.

### Empirical probes (2026-12-21)

These probes ran in the `feat/sandbox-isolation-step1` worktree against `OpenShell 0.1.12` and `SBX 0.57.0`.

OpenShell `0.1.12` probes (`proof-boundary-0112`, `dotfiles-openshell-sandbox:local`, `github-read-only.yaml`):

- **Version and gateway**: `openshell --version` returned `openshell 0.1.12` (exit 0). `openshell status` connected to `openshell-microvm` at `https://127.0.0.1:17671` (mTLS, exit 0). `openshell doctor check` passed with Docker `29.7.2` (exit 0).
- **Policy updates and validation**: Added `/sandbox/.codex-dispatch` to `filesystem_policy.read_write` in [`github-read-only.yaml`](../../src/openshell/policies/dotfiles/github-read-only.yaml) and [`github-push.yaml`](../../src/openshell/policies/dotfiles/github-push.yaml), and updated [`tests/integration/test_openshell.py`](../../tests/integration/test_openshell.py). `openshell policy lint` exited 0 (`Policy is valid (offline)`) for `github-read-only.yaml`, `github-push.yaml`, and `chezmoi-skills/task.yaml`. `pytest tests/integration/test_openshell.py -q` exited 0 (`41 passed in 3.58s`).
- **Cold start and guest state**: Cold start plus probe command exited 0 in `ELAPSED_MS=3582` (cached root disk, `512 MB`). `HOME=/sandbox`, `CODEX_HOME=<unset>`. `/sandbox/.codex-dispatch` was writable (`CODEX_DISPATCH_RW=OK`). No `auth.json` existed in `/sandbox/.codex` or `/sandbox/.codex-dispatch`.
- **Host isolation**: `/home` returned `Permission denied`, `/home/mkobit` returned `No such file or directory`, `/sandbox/.ssh` was missing, and `/sandbox/.gnupg` was empty.
- **PTY check**: `/dev/ptmx` exists (`crw-rw-rw- root:root 5, 2`), `/dev/pts` returned `Permission denied`, and `pty.openpty()` raised `OSError: out of pty devices`.
- **Egress checks**:
  - Unallowlisted `curl -sS -m 10 -i https://example.com`: exit 7 (`Failed to connect to example.com port 443 after 6 ms`).
  - Unallowlisted `git ls-remote https://example.com/repo.git HEAD`: exit 128 (`Failed to connect to example.com port 443 after 4 ms`).
  - Allowlisted `git ls-remote https://github.com/mkobit/dotfiles.git HEAD`: exit 0 (`caac290a4f0c77ce973fda88d2e100f9acd3dad3 HEAD`).
  - Disallowed GitHub path `git ls-remote https://github.com/octocat/Hello-World.git HEAD`: exit 128 (`The requested URL returned error: 403`).
- **Native denial logs and teardown persistence**: Before deletion, `openshell -g openshell-microvm logs proof-boundary-0112 --source sandbox -n 200` (exit 0) emitted structured `[OCSF ] [ocsf]` events (`NET:REFUSE` `policy_dns_ineligible`, `NET:OPEN` `transparent_tcp_policy_denied`, `HTTP:GET ALLOWED` for `dotfiles.git`, and `HTTP:GET DENIED` `L7_REQUEST` for `Hello-World.git`). Query strings (such as `?service=git-upload-pack`) were redacted and no credentials appeared. `journalctl --user -u openshell-microvm` logged gateway lifecycle, gRPC, and OCSF auth events only—not guest OPA/L7 denials. After `openshell -g openshell-microvm sandbox delete proof-boundary-0112` (exit 0), `logs proof-boundary-0112 --source sandbox -n 50` exited 1 (`sandbox not found`).

SBX `0.57.0` probes (`sbx-proof-057`, `docker.io/sbx/codex@sha256:53110f994db3cf51591726d5f3381bc7c0d8d2c456cad4e805aa13280e2c3e05`, no workspace mount, no `.sbx/kit` mixin):

- **Version and daemon**: `sbx --version` returned `sbx version v0.57.0 9d19048e5ee8fb0caeefbb564ec858260a6ce6dc (build 49778848696.1)` (exit 0), matching [`sbx.toml`](../../src/chezmoi/.chezmoidata/bin/sbx.toml). `sbx diagnose` exited 0 (`17 passed · 4 skipped`, daemon healthy `v0.57.0`, global network policy `balanced, modified`).
- **Pin and kit-ref drift**: [`sbxenv.yaml`](../../.sbx/sbxenv.yaml) still pins `agent: sbx-kit-codex` and `docker.io/docker/sbx-kit-codex@sha256:f808ef79b5aae10dcfd896dc898e16cbfd806bcd16c9699d208ccb99001eaf76`, which now returns HTTP 404 on Docker Hub and HTTP 401 on `registry-1.docker.io`. Built-in `codex` now resolves to `docker.io/sbx/codex:latest` (`sha256:53110f994db3cf51591726d5f3381bc7c0d8d2c456cad4e805aa13280e2c3e05`). [`.sbx/kit/install.sh`](../../.sbx/kit/install.sh) still pins `mise@2026.10.18` (vs host `v2026.11.15`) and `python = "3.14.7"` (vs host `3.14.10`); `uv = "0.12.10"` matches. [`tests/integration/test_sbx_project_environment.py`](../../tests/integration/test_sbx_project_environment.py) passes (`10 passed in 0.07s`, exit 0) because it asserts the old `sbx-kit-codex` ref and `mise@2026.10.18` cutoff (`2026-10-24T05:50:09Z`). `chezmoi = "2.74.0"` and `github:gastownhall/beads = "1.3.2"` have no `src/chezmoi/.chezmoidata/bin/` entries.
- **Offline validation and worktree launch**: `sbx kit validate --offline ./.sbx/kit` exited 1 (v3 source kit has no kit builder configured). `sbx env plan .sbx/sbxenv.yaml --name sbx-proof-057` exited 0. `sbx env create .sbx/sbxenv.yaml --name sbx-proof-057 --force --no-input` exited 1 (`ELAPSED_MS=659`) on the retired `docker.io/docker/sbx-kit-codex` ref (HTTP 401). A scratch `sbxenv.yaml` with `agent: codex` and `clone: true` exited 1 (`ELAPSED_MS=991`): `--clone is not supported when run from a Git worktree (...); run from the main repository instead`.
- **Cold start and guest state**: `sbx create --name sbx-proof-057 --no-input --no-progress <kit>` exited 0 in `ELAPSED_MS=65201` (`OpenAI — using stored OAuth credentials`). Guest environment: `HOME=/home/agent`, `PWD=/home/agent/workspace`, `USER=uid=1000(agent)`. `codex-cli 0.179.0` was present at `/home/agent/.local/bin/codex` with `/home/agent/.codex/auth.json` (40 bytes). `agy` was not installed. `python3` `pty.openpty()` succeeded (`PTY=OK`, `/dev/ptmx -> pts/ptmx`, `crw-rw-rw- 5, 2`).
- **Host isolation**: `/home/mkobit`, `/home/mkobit/.local/share/chezmoi`, `/home/agent/.ssh`, and `/home/agent/.gnupg` all returned `No such file or directory`.
- **Egress checks**:
  - Unallowlisted `curl -sS -m 10 -i "https://example.com/?token=redaction-test-123"`: exit 0, proxy returned `HTTP/1.1 403 Forbidden` with body `Approval required for example.com:443.` (fail closed).
  - Allowlisted `curl -sS -m 10 -i "https://api.openai.com/v1/models"`: allowed by proxy (`api.openai.com:443`), reached OpenAI upstream (`Openai-Processing-Ms: 104`), returned upstream HTTP 403 (no auth header passed by `curl`).
  - Allowlisted `curl -sS -m 10 -i "https://github.com/mkobit/dotfiles"`: allowed by proxy (`github.com:443`, `forward-bypass`), returned `HTTP/2 200`.
- **Native denial logs and teardown persistence**: Before teardown, `sbx policy log sbx-proof-057 --json` (exit 0) listed `allowed` (`github.com:443`, `api.openai.com:443`) and `blocked` (`example.com:443`, `proxy_type: "forward"`, `reason: "No matching allow rule (default deny)"`, `count: 2`). Logs are host-level only; paths and query strings (`/?token=redaction-test-123`) were omitted. After `sbx rm --force sbx-proof-057` (exit 0) and `sbx policy approval ls` (exit 0, `No pending approvals.`), `sbx policy log sbx-proof-057 --json` still exited 0 with identical `allowed` and `blocked` entries.

### Guest signing key boundary

- **Preferred direction (decided `2026-12-21`)**: Do **not** use a host-side signing relay and avoid copying a human private key into worker guests. Use a **GitHub App** with its own identity (separate from the human account) so commits created via the GitHub API or merged/squashed on GitHub receive GitHub-managed signatures (`Verified`). Branch rulesets have no bypass actors. The `mkobit/dotfiles` rulesets intentionally require zero approving reviews (see [merge approval and merge gate](sandbox-github-app.md#merge-approval-and-merge-gate)).
- **VCS-agnostic authorization and provenance**: Separate *who produced the commit* (the GitHub App signature) from *who authorized the work* (originating prompt reference/hash, Beads issue ID, or approval metadata attached to the commit or pull request).
- **Verified fallback (Option A, direct SSH)**: Direct guest signing with a dedicated, passphrase-free ED25519 SSH key (`~/.ssh/sandbox-commit-signing`, `SHA256:WIYbsHaPfw9jXqxchCNAPV4EjbEdHB84zxfHuzz/ZX4`) copied via `sbx cp` outside the workspace was verified on `SBX 0.57.0` (`2026-12-21`), but a compromised guest can read the private key bytes. Keep GPG `sec#` notes in [`.sbx/README.md`](../../.sbx/README.md) as historical reference only.

### AGY shell boundary

- **Decision (resolved)**: Routine AGY tasks **do** need guest shell access. OpenShell's `/dev/ptmx` failure (`/dev/pts` `Permission denied`, `pty.openpty()` raises `OSError: out of pty devices`) is therefore a real blocker for running AGY inside OpenShell.
- **Current runner status**: AGY also has login, file-binding, and file-copying blockers pending an open upstream issue filed by the user. Codex is the initial autonomous guest runner while AGY remains tracked.
- **Safety rule**: Do not run arbitrary guest-edited build or test scripts directly on the host; inspect guest diffs on the host only with read-only Git commands (`core.hooksPath=/dev/null` and symlink checks).

### Open unknowns

- `[⚠️ UNVERIFIED]` **Auth token rotation and expiry**: Short-lived provider token renewal and fail-closed abort behavior during long autonomous OpenShell and SBX runs.
- **Current SBX kit state (updated after #1457)**: [`sbxenv.yaml`](../../.sbx/sbxenv.yaml) now uses `agent: codex`, `clone: true`, and the local `./kit` v3 mixin with no `docker.io` refs. [`.sbx/kit/Dockerfile`](../../.sbx/kit/Dockerfile) pre-stages `mise@2026.11.15`, `python@3.14.10`, `uv@0.12.10`, and `chezmoi@2.74.0` (`FROM scratch`). Publishing an OCI kit to `ghcr.io` remains deferred.
- `[⚠️ UNVERIFIED]` **Agent Plugins 1.1 runtime format**: Confirm whether existing chezmoi/image builds are actually a bottleneck (vs. `3.58 s` cached OpenShell or `65.2 s` SBX cold start) before building dynamic plugin reload.
- `[⚠️ UNVERIFIED]` **Zero-network task path**: Confirm whether zero-network tasks remain required now that `sidekick.py` is removed, and how native OpenShell/SBX policies express zero egress.
- **Multi-sandbox scale (`~10x` parallel)**: Neither runtime has been benchmarked provisioning ~10 concurrent disposable sandboxes coordinating over a shared Beads backlog and lightweight message board.

## Step 1 runtime selection rubric

| Gate | OpenShell (`0.1.12`) | SBX (`0.57.0`) |
| --- | --- | --- |
| Egress fail-closed blocking | **PASS** — `curl -sS -m 10 -i https://example.com` (exit 7, `Failed to connect`); `git ls-remote https://example.com/repo.git HEAD` (exit 128); disallowed GitHub path `octocat/Hello-World.git` (exit 128, HTTP 403). | **PASS** — `curl -sS -m 10 -i "https://example.com/?token=redaction-test-123"` (exit 0, proxy `HTTP/1.1 403 Forbidden`, `Approval required for example.com:443.`). Domain-only policy (no L7 path/method rules). |
| Host isolation | **PASS** — `/home` `Permission denied`, `/home/mkobit` missing, `/sandbox/.ssh` missing, `/sandbox/.gnupg` empty. | **PASS** — `/home/mkobit`, `/home/mkobit/.local/share/chezmoi`, `/home/agent/.ssh`, and `/home/agent/.gnupg` all `No such file or directory`. |
| Allowlisted endpoints | **PASS** — `git ls-remote https://github.com/mkobit/dotfiles.git HEAD` (exit 0, `caac290a...`). | **PASS** — `curl https://github.com/mkobit/dotfiles` (`HTTP/2 200`); `curl https://api.openai.com/v1/models` allowed by proxy, reached upstream (HTTP 403 without auth header). |
| Persistent host-side egress-denial logs after teardown | **FAIL** — Before delete: `openshell -g openshell-microvm logs proof-boundary-0112 --source sandbox -n 200` (exit 0, OCSF events, query strings redacted). After delete: exits 1 (`sandbox not found`). `journalctl --user -u openshell-microvm` has no guest denials. | **PASS** — `sbx policy log sbx-proof-057 --json` exits 0 both before and after `sbx rm --force sbx-proof-057` with identical `allowed` and `blocked` entries (host-level only; path/query redacted). |
| Worktree / clone launch | **N/A** — Uses explicit repo clones or source snapshots rather than `--clone`. | **FAIL (worktree)** / **PASS (clone/main repo rule)** — `sbx env plan` exits 0; `sbx env create --clone` exits 1 from a Git worktree (`--clone is not supported when run from a Git worktree`). `sbx env create` on current `.sbx/sbxenv.yaml` exits 1 on the retired `sbx-kit-codex` ref (HTTP 401). |
| Offline validation / pin hygiene | **PASS** — `openshell policy lint` exits 0 (`Policy is valid (offline)`) on all 3 policies; `pytest tests/integration/test_openshell.py -q` exits 0 (`41 passed`). | **FAIL (historical `2026-12-21` probe)** — `sbx kit validate --offline ./.sbx/kit` exits 1 (no kit builder configured). At probe time, `.sbx/sbxenv.yaml` pinned retired `docker.io/docker/sbx-kit-codex` and `.sbx/kit/install.sh` lagged host pins; both were later fixed in #1457. |
| Cold-start latency | **PASS (faster cached)** — `ELAPSED_MS=3582` (`3.58 s`, cached `512 MB` root disk); earlier `2.83 GB` image took `1m25s`. | **PASS (warm)** — `ELAPSED_MS=4965` (`4.97 s`) warm/cached create; `ELAPSED_MS=65201` (`65.2 s`) was the first uncached pull/create of `docker.io/sbx/codex`. |
| AGY / PTY shell boundary | **FAIL** — `/dev/pts` `Permission denied`; `pty.openpty()` raises `OSError: out of pty devices`. | **PASS (PTY)** — `pty.openpty()` succeeds (`PTY=OK`, `/dev/ptmx -> pts/ptmx`). `agy` is not installed in the stock `codex` kit image. |
| Codex auth and writable state | **WARN** — `/sandbox/.codex-dispatch` is writable (`CODEX_DISPATCH_RW=OK`) after policy edit, but no `auth.json` exists by default and non-JWT placeholder still requires `auth.json` synthesis (previously done in the retired `run.py` pilot). | **PASS** — Built-in `docker.io/sbx/codex` kit provisions `codex-cli 0.179.0` and `/home/agent/.codex/auth.json` (40 bytes) using stored OAuth credentials. |
| Direct guest commit signing | `[⚠️ UNVERIFIED]` — **Active immediate gate** (only sequenced as Step 2 in the prior draft; signing identity principal decided). | **PASS (Option A, direct SSH)** — Dedicated ED25519 key `~/.ssh/sandbox-commit-signing` (`SHA256:WIYbsHaPfw9jXqxchCNAPV4EjbEdHB84zxfHuzz/ZX4`, passphrase-free) copied via `sbx cp` outside workspace; host `git verify-commit` exit 0 (`Good "git" signature`); `KEY_LEAK_IN_REPO=NO`, `KEY_LEAK_IN_DIAGNOSE=NO`, `KEY_LEAK_IN_POLICY_LOG=NO`. |

### Verification methodology

Each row in the Step 1 comparison table was measured on `2026-12-21` with one disposable guest per runtime:

- **OpenShell (`proof-boundary-0112`)**: Image `dotfiles-openshell-sandbox:local` with `github-read-only.yaml` on gateway `openshell-microvm` (`https://127.0.0.1:17671`, Docker `29.7.2`).
- **SBX (`sbx-proof-057`)**: Built-in kit `docker.io/sbx/codex@sha256:53110f994db3cf51591726d5f3381bc7c0d8d2c456cad4e805aa13280e2c3e05` with no workspace mount and no `.sbx/kit` mixin.
- **Unallowlisted egress check**: Ran `curl -sS -m 10 -i https://example.com` and `git ls-remote https://example.com/repo.git HEAD` inside OpenShell; ran `curl -sS -m 10 -i "https://example.com/?token=redaction-test-123"` inside SBX (also testing query-string redaction).
- **Allowlisted egress check**: Ran `git ls-remote https://github.com/mkobit/dotfiles.git HEAD` and disallowed `https://github.com/octocat/Hello-World.git` inside OpenShell; ran `curl -sS -m 10 -i "https://api.openai.com/v1/models"` and `curl -sS -m 10 -i "https://github.com/mkobit/dotfiles"` inside SBX.
- **Host isolation check**: Probed `/home`, `/home/mkobit`, `/home/mkobit/.local/share/chezmoi`, and guest `.ssh`/`.gnupg` paths from inside each guest.
- **Pre/post-teardown log check**:
  - OpenShell: Ran `openshell -g openshell-microvm logs proof-boundary-0112 --source sandbox -n 200` before `sandbox delete`, checked `journalctl --user -u openshell-microvm`, and re-ran `logs proof-boundary-0112 --source sandbox -n 50` after delete.
  - SBX: Ran `sbx policy log sbx-proof-057 --json` before `sbx rm --force sbx-proof-057`, checked `sbx policy approval ls`, and re-ran `sbx policy log sbx-proof-057 --json` after removal.
- **Worktree and offline validation**: Ran `openshell policy lint` on the 3 policies and `pytest tests/integration/test_openshell.py -q`. Ran `sbx kit validate --offline ./.sbx/kit`, `sbx env plan`, and `sbx env create` from the worktree (plus a scratch `sbxenv.yaml` with `agent: codex`, `clone: true`).
- **PTY and Codex state check**: Inspected `/dev/ptmx`, `/dev/pts`, ran Python `pty.openpty()`, checked `/sandbox/.codex-dispatch` writability (OpenShell), and checked `codex-cli` version and `auth.json` presence (both).
- **Cold-start timing**: Recorded `ELAPSED_MS` for OpenShell cold start plus probe command (`3582 ms`, cached `512 MB` root disk), first uncached `sbx create` (`65201 ms`), and warm/cached `sbx create --name sbx-warm-probe` (`4965 ms`).
- **SBX kit builder and non-`docker.io` inspection**: `sbx kit builder status` reports `sbx-kit-builder` (stopped, local kit registry `127.0.0.1:5411` reachable, internal builder image `docker.io/docker/sbx-kit-builder:1`). `sbx kit inspect docker.io/sbx/codex@sha256:5311...` shows a `schemaVersion: v3` `sandbox` kit (`codex` with `--dangerously-bypass-approvals-and-sandbox`). `sbx create` supports local directory, ZIP, Git, and non-`docker.io` OCI kit references (and `sbx settings set kit.shortcuts.codex <ref>`). `sbx secret` handles only HTTP API service secrets and host-only registry credentials. It has no signing proxy.
- **Direct SSH commit-signing proof (`sbx-ssh-sign-proof`)**: Copied `~/.ssh/sandbox-commit-signing` and `.pub` via `sbx cp` into `/home/agent/.ssh/` (mode `0600`/`0644`, outside workspace), committed in `/tmp/sign-proof` with `gpg.format=ssh`, exported a bundle via `sbx cp`, and ran `git -c core.hooksPath=/dev/null -c gpg.ssh.allowedSignersFile=... verify-commit HEAD` on the host (`HOST_VERIFY_RC=0`, `Good "git" signature` for `SHA256:WIYbsHaPfw9jXqxchCNAPV4EjbEdHB84zxfHuzz/ZX4`). Confirmed no `BEGIN OPENSSH PRIVATE KEY` marker in the repo, `sbx diagnose --format json`, or `sbx policy log --json`.

### SSH agent forwarding

SBX `0.57.0` sets `ssh.agentForwardingEnabled` to `true` by default. A guest then lists the keys in the host SSH agent and signs with them, if one of its kits requests `com.docker.sandbox/ssh-agent@1` ([Docker credentials documentation](https://docs.docker.com/ai/sandboxes/security/credentials/)).
[`settings.toml`](../../src/chezmoi/.chezmoidata/sbx/settings.toml) sets it to `false`, and `chezmoi apply` applies it.

Probes on `2026-12-25` used a disposable host agent with one test key and a mixin that requests the agent:

- With `true`, `ssh-add -l` in the guest listed the test key.
- With `false`, the same guest lost access in less than 10 seconds, before a daemon restart. SBX refused to create a new guest with that mixin.
- With `false` after a daemon restart, a new `shell` guest had no `SSH_AUTH_SOCK` and no agent socket.

SBX prints that the change needs a daemon restart. The script does not restart the daemon, because a restart stops all sandboxes and the probe shows that new connections are blocked without one.
`sbx settings get --json ssh.agentForwardingEnabled` states that a connection that is already open stays active, so restart the daemon after the first apply if a guest was running.

SBX cannot read this setting without a Docker sign-in (`administrator settings are unavailable`).
On a signed-out host, `chezmoi apply` shows a warning and forwarding stays on.
Run `sbx login`, then `chezmoi apply`, before you create a guest.

### Recommendation

Select **SBX `0.57.0`** as the primary autonomous coding sandbox runtime for the target operating model: a simple, user-facing tool that can provision ~10 disposable sandboxes coordinating over a shared Beads backlog and lightweight message board, without enterprise gateway complexity.

Reasons:

- **Persistent post-teardown denial logs**: SBX meets the observability requirement out of the box (`sbx policy log <name> --json` exits 0 after `sbx rm --force`), whereas OpenShell `0.1.12` discards guest denial logs on sandbox deletion.
- **Working PTY**: `pty.openpty()` succeeds inside SBX, removing the `/dev/ptmx` blocker that blocks routine AGY shell access in OpenShell. (AGY itself still has login, file-binding, and file-copying blockers pending an open upstream issue, so Codex is the initial autonomous guest runner.)
- **Native Codex OAuth auth**: Built-in `docker.io/sbx/codex` configures `/home/agent/.codex/auth.json` without `auth.json` synthesis workarounds or JWT placeholder shims.
- **Minimal custom plumbing**: SBX fits a lightweight multi-sandbox workflow without custom gateway provider profiles, `auth.json` synthesis, or `github-askpass` shims.

Trade-off caveats:

- **Signing key exposure options (SSH)**: `sbx 0.57.0` can forward the host SSH agent, and `chezmoi apply` turns that off (see [SSH agent forwarding](#ssh-agent-forwarding)). Three options remain:
  - **Option A (proven above)**: Copy dedicated passphrase-free `~/.ssh/sandbox-commit-signing` into the guest outside the workspace (`sbx cp`). Zero relay plumbing, but a compromised guest can read the key bytes.
  - **Option B (secret stays off the guest)**: Keep the key on the host or a dedicated signer guest behind one narrow allowlisted signing endpoint/socket (fits alongside a future shared coordinator/Beads guest). Guest cannot read the key bytes, but can still request signatures while alive unless checked.
  - **Option C (no guest signing)**: Guest commits unsigned; host or GitHub App signs when pushing or merging.
- OpenShell `0.1.12` beats SBX `0.57.0` on L7 path/method egress allowlisting (blocking `octocat/Hello-World.git` while allowing `mkobit/dotfiles.git`) and slightly beats warm cached startup (`3.58 s` OpenShell vs `4.97 s` warm SBX; `65.2 s` was first uncached pull/create).
- Fleet-scale parallel startup (`~10` concurrent sandboxes) is not yet measured, though warm single-guest startup is now confirmed at `4.97 s`.

Open SBX remediation items before or during direct signing and delivery verification:

- **Do not use `docker.io` or Docker-hosted images**: Replace the retired `docker.io/docker/sbx-kit-codex` ref (which now returns HTTP 404/401) in [`sbxenv.yaml`](../../.sbx/sbxenv.yaml), and avoid `docker.io` and Docker-hosted images anywhere as long as SBX supports kits and overlays from alternate non-login registries (such as `ghcr.io`). Verify alternate-registry kit/overlay loading before updating the kit spec.
- Update stale `mise@2026.10.18` and `python = "3.14.7"` pins in [`.sbx/kit/install.sh`](../../.sbx/kit/install.sh) to align with host [`mise.toml`](../../src/chezmoi/.chezmoidata/bin/mise.toml) and [global tools](../../src/chezmoi/.chezmoidata/mise_global_tools.toml) (`v2026.11.15`, `python = "3.14.10"`).
- Update [`tests/integration/test_sbx_project_environment.py`](../../tests/integration/test_sbx_project_environment.py) to match the updated kit ref and `mise` pin cutoff.
- Run `sbx env create --clone` from a fresh clone, not from a checkout in daily use or a Git worktree. The guest can read every file in the mounted directory, including untracked files.
- Mitigate domain-only `github.com` egress with a short-lived GitHub App installation token scoped to the one target repository and protected by GitHub branch rulesets (see [GitHub App token brokerage](sandbox-github-app.md)).

### Phased retirement plan (pending user confirmation)

Do not delete any OpenShell scripts, policies, or `agent-workflows` skills until the user confirms SBX `0.57.0` as the primary runtime.

1. **After runtime confirmation**: Keep OpenShell files read-only as fallback documentation during Step 2. Freeze new OpenShell feature work.
2. **During Step 2 (direct guest commit signing on SBX)**: Mark `src/openshell/tools/sign-commit.py` deprecated once SBX direct signing passes.
3. **During Step 3 (scoped GitHub delivery on SBX)**: Retire `src/openshell/tools/sign-commit.py`, `src/openshell/tools/task-checkpoint.py`, `src/openshell/guest/github-delivery/delivery.py`, and (once zero-network requirements are settled) `src/openshell/tools/sidekick.py`.
4. **After Step 3 passes**: Archive or remove the remaining OpenShell runtime wrappers (`github-check.py`, `github-delivery-profile.py`, `github-askpass`, pilot `run.py`/`setup.sh`) and consolidate `agent-workflows` skills (`exact_openshell-sandboxes`, `exact_sbx-orchestrator`, `exact_worker-handoff`, `exact_repo-bootstrap`, `exact_architect-scoping`).

## Script and skill inventory

No scripts or skills are deleted by this document. Classifications guide cleanup once one primary runtime is selected.

### OpenShell scripts

| Path | Role | Classification |
| --- | --- | --- |
| `src/openshell/tools/sign-commit.py` | Routes guest Git signing requests to a host key via the `GUEST_SIGNER` wrapper | **Removed** (retired in favor of GitHub App API workflows) |
| `src/openshell/tools/sidekick.py` | Zero-network source snapshot launcher and collector | **Removed** (retired in favor of native OpenShell/SBX workflows) |
| `src/openshell/tools/github-check.py` | Disposable read-only GitHub checkout helper | **Removed** (retired in favor of native `openshell sandbox create` with `github-read-only.yaml`) |
| `src/openshell/tools/github-delivery-profile.py` | Renders per-repo GitHub provider profile JSON | **Removed** (retired in favor of GitHub App API workflows) |
| `src/openshell/tools/task-checkpoint.py` | Validates host task and progress checkpoint JSON | **Removed** (retired custom state-coordination tooling) |
| `src/openshell/guest/github-delivery/delivery.py` | Guest Git and Beads (`bd`, the issue tracker CLI) delivery runner | **Removed** (retired in favor of native `git`, `gh`, and GitHub App API workflows) |
| `src/openshell/guest/github-delivery/github-askpass` | Supplies OpenShell placeholder to Git over HTTPS (`149` bytes) | **Removed** (retired with `delivery.py`) |
| `src/openshell/pilots/chezmoi-skills/run.py` | Pilot launcher including `auth.json` synthesis | **Removed** (retired with explicit approval) |
| `src/openshell/pilots/chezmoi-skills/setup.sh` | Pilot tool setup script | **Removed** (retired with explicit approval) |
| `src/chezmoi/dot_local/bin/executable_agy-openshell-auth-init` | Guest AGY placeholder token initializer | **Removed** (retired with explicit approval) |
| `src/chezmoi/dot_local/bin/executable_openshell-doctor.tmpl` | Host OpenShell doctor wrapper | **Removed** (retired in favor of native `openshell doctor`) |
| `src/chezmoi/dot_local/bin/executable_openshell-enroll-github-app.tmpl` | Host GitHub App secret enrollment wrapper | **Removed** (retired in favor of native `openshell secret`) |

### SBX artifacts

| Path | Role | Classification |
| --- | --- | --- |
| [`.sbx/sbxenv.yaml`](../../.sbx/sbxenv.yaml) | Repository environment using `agent: codex`, `clone: true`, and `./kit` | **Keep** as active SBX environment |
| [`.sbx/kit/spec.yaml`](../../.sbx/kit/spec.yaml) | v3 mixin defining domain allowlists and install lifecycle hooks | **Keep** while SBX is evaluated |
| [`.sbx/kit/Dockerfile`](../../.sbx/kit/Dockerfile) | Pre-stages `mise`, `uv`, `chezmoi`, and `python` and packages `install.sh` (`FROM scratch`) | **Keep** aligned with host [`mise.toml`](../../src/chezmoi/.chezmoidata/bin/mise.toml) and [global tools](../../src/chezmoi/.chezmoidata/mise_global_tools.toml) |
| [`.sbx/kit/install.sh`](../../.sbx/kit/install.sh) | Installs missing system packages and runs `uv sync --all-packages --frozen` | **Keep** as active SBX install hook |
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

1. **Prove egress deny, observability, and pick one primary runtime.** Completed on `2026-12-21` for OpenShell `0.1.12` and SBX `0.57.0` (see [Step 1 runtime selection rubric](#step-1-runtime-selection-rubric)). Recommended runtime: **SBX `0.57.0`**, pending user confirmation before deleting any OpenShell wrappers or skills.
2. **Prove direct guest commit signing (active immediate gate).** This gate was only sequenced as Step 2 in the prior draft; the signing identity principal is decided (human account signing-only subkey for now; separate bot account or GitHub App remains a future option). Import a dedicated, passphrase-free signing-only subkey (short-lived GPG `sec#` Ed25519 or dedicated SSH key) via native transfer outside the workspace into a fresh guest, create a signed commit (using `--batch --pinentry-mode error` for GPG subkeys), verify the signature on the host with safe Git config, and confirm the key never enters Git state, history, or diagnostic logs.
3. **Prove scoped GitHub delivery and retire legacy relays.** Run one end-to-end task in a repository protected by GitHub rulesets (pull request required, no bypass actors, required CI checks) using a short-lived GitHub App installation token so the guest publishes a commit, opens a PR, and (when authorized) merges directly. A `Verified` App API commit passed on SBX `0.57.0` on `2026-12-22`; this document records no guest-run PR or merge. The legacy relays are removed (see [OpenShell scripts](#openshell-scripts)).
4. **Deferred: plugin reload and coordination endpoint.** Only after steps 1–3 pass, evaluate whether Agent Plugins 1.1 requires dynamic loading beyond existing image builds. When agent-to-agent coordination is needed, add one allowlisted, authenticated, per-task-scoped endpoint on top of the verified isolation boundary.
