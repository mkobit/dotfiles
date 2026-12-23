# Sandbox coordination design

This document defines the future isolated-network coordination topology for multiple autonomous coding agent sandboxes on SBX (`0.57.0`).
It builds on the [sandbox isolation design](sandbox-isolation.md) and the [SBX AGY pilot](sbx-agy-pilot.md).

> [!IMPORTANT]
> This is a future design. Nothing in this document is implemented yet.
> Do not delete any OpenShell scripts or `agent-workflows` skills until the user gives explicit approval.

Status markers used in this document:

- `[UNVERIFIED]`: Behavior or limit not yet tested on `SBX 0.57.0` or the pinned Beads (`bd`) version.
- `[OPEN]`: Design decision awaiting user confirmation or benchmark data.
- Unmarked statements reflect CLI help output and probes recorded in this repository.

## Goals and non-goals

Goals:

- Run ~10 concurrent disposable worker sandboxes (`codex`, `claude`, and future `agy`) on a single host.
- Share one authoritative Beads backlog and one lightweight message board without exposing either service to the host LAN or the public internet.
- Mix deterministic flows (CI/check runners, GitHub App delivery broker, state transitions) with agentic workers through the same task state.
- Keep host-side audit logs persistent after worker teardown.
- Use minimal custom code and keep the logical coordination contract **completely decoupled from SBX and OpenShell**.

### Runtime-neutral coordination principle

The coordination topology below is one possible isolated SBX deployment of a broader, runtime-neutral contract.
Workers and deterministic tools should interact with a minimal logical contract (task claim/update, artifact pointer, append-only status message) that does **not** depend on SBX or OpenShell internals.
That contract can sit on any suitable transport or harness feature:

- Plain HTTP/`curl` calls between shells against a single allowlisted endpoint.
- Shared text files or git-backed logs where filesystem isolation allows.
- An existing open-source message board, queue, or Beads (`bd serve`) server.
- Reusable agent skills defining handoff formats.
- Native harness message passing or shared whiteboards, inside one sandbox only. The AGY swarm board is a local file of one AGY installation, so it cannot connect sandboxes ([research PR](https://github.com/mkobit/dotfiles/pull/1502)).
- External session/remote-dispatch tools (such as `rex`/`herdr`).

Runtime isolation (network boundary, default-deny egress, host-side audit logs) wraps whichever transport is selected.

Non-goals for this document:

- Implementing the coordinator server, TLS termination, or message-board API.
- Replacing the v1 single-guest native Beads replica sync documented in the [SBX AGY pilot](sbx-agy-pilot.md#guest-tracker-route).
- Moving human signing keys or the GitHub App `.pem` key into any worker guest.
- Deleting OpenShell wrappers, policies, or `agent-workflows` skills.

## Observed runtime capabilities

These observations come from read-only CLI inspection on `2026-12-21` (no daemons started, no keys read or copied):

### SBX `0.57.0` networking and storage

- There is no `sbx network` subcommand in `SBX 0.57.0`. Network control uses `sbx policy` rules (`default-deny-all`, `sbx policy allow network`, `sbx policy deny`, `sbx policy log`).
- `sbx policy allow network --sandbox <name>` supports per-sandbox rules, TCP/UDP selection, and HTTP `--method`, `--path`, and `--query` filters.
- `sbx policy --help` documents three hostname-matching limits:
  1. When the proxy does not decrypt TLS, it does not inspect the inner HTTP `Host` or `:authority`.
  2. On cleartext HTTP sent through `CONNECT` or without `HTTP_PROXY`, the proxy checks only the first request's `Host` on each connection.
  3. An IP-literal connection is allowed when any hostname resolved to that address is allowed, even if another hostname on that address is denied.
- `sbx port publish <sandbox> [[HOST_IP:]HOST_PORT:]SANDBOX_PORT[/PROTOCOL]` binds to loopback (`127.0.0.1` / `::1`) when `HOST_IP` is omitted. A local sandbox stops forwarding when it stops unless detached (`sbx run -d`) or held by an attached `sbx exec`.
- `sbx volume` retains local `volume@1` block volumes on the host disk (512 MiB default sparse limit when undeclared; host space is not pre-reserved). They survive sandbox removal for the same sandbox name, are not replicated, and are destroyed by host disk loss or `sbx reset`. Creating and inspecting named volumes requires `--cloud`.
- `sbx policy log <name> --json` persists on the host after `sbx rm --force`, with paths and query strings redacted (verified in [sandbox isolation design](sandbox-isolation.md#empirical-probes-2026-12-21)).
- `sbx settings ls --json` exposes `tls.allowNegativeSerial` (`false`), `tls.postQuantumKeyExchange` (`true`), `secret.allowPlaintextHTTP` (`none`), `egress.maxPendingConnections` (`1024`), `egress.maxPendingConnectionsPerSandbox` (`256`), and `egress.stalledConnectionTimeoutSeconds` (`30`), with **no TLS-decryption toggle**.

### OpenShell `0.1.12` service exposure and policy

- `openshell service expose <sandbox> <target-port> [service]` exposes an HTTP service on a sandbox loopback port through the gateway.
  - `--authorization-mode` accepts `strip` (default) or `bearer-passthrough`.
  - `--backend-http-version` accepts `1.1` (default) or `2` (HTTP/2 requires the supervisor application listener).
- `openshell policy update` supports incremental L4 and L7 endpoint rules:
  - `--add-endpoint host:port[:access[:protocol[:enforcement[:options]]]]` (options include `allowed-ip=...`, credential rewrite flags, and `allow-uninspected-credentials`).
  - `--add-allow` / `--add-deny` with `host:port[,port...]:METHOD:path_glob`, scoped by `--rule-name` and `--binary` or `--any-binary`.
- `openshell status` connects to the local `openshell-microvm` gateway at `https://127.0.0.1:17671` with mTLS transport.

### Beads `bd` HTTP server and CLI (`1.4.2` pinned)

> [!NOTE]
> `.mise/config.toml`, `.mise/mise.lock`, and `src/chezmoi/dot_local/share/sbx-kits/beads/Dockerfile` all pin `github:gastownhall/beads = "1.4.2"`.
> `.sbx/kit/install.sh` no longer pins `bd` directly.
> Direct `--help` comparison against `1.3.2` (`9b65b9e19`) shows `bd connect` is absent in `1.3.2` and present in `1.4.2` (`581c4b783`).
> All `bd serve` flags below match across both versions; `1.4.2` adds `--large-apply-ceiling duration` (default `5m0s`), `bd dolt secure-root`, and `bd ready --flat`.
> `bd reclaim`, `bd provenance`, and `bd backup` have identical `--help` output; `bd heartbeat` flags match (1.4.2 help clarifies that lease refresh writes no Dolt commit, while initial re-arm commits once).

- `bd init` defaults to embedded Dolt (`.beads/embeddeddolt`, `2.4 MiB` baseline after migrations).
  - A 10-process concurrent claim race on one issue in embedded mode completed atomically (`1 WIN`, `9 LOSE`, `issue already claimed`) in `5.80 s`. Single-sandbox embedded-Dolt workflows are **not blocked**.
  - However, `bd serve` **refuses** embedded Dolt (`bd serve requires a Dolt SQL server; this workspace uses embedded Dolt`).
  - Server mode (`bd init --server`) requires an external `dolt` binary on `PATH` (not yet installed on the base host; tracked via the reusable `dolt` SBX kit in `dotfiles-8sv.9`).

- `bd serve` exposes the Beads HTTP API (`/v0`) backed by the Dolt SQL server:
  - `--addr <IP:PORT>` binds a numeric IP literal (default `127.0.0.1:0`). Use a fixed port for mutual exclusion.
  - `--allow-non-loopback` requires `--auth-token-file` (one token per line, hot-reloaded within ~1 second without restart). Never pass `--insecure-no-auth`.
  - `--allowed-host <host>` (repeatable, exact match, no wildcards) guards against DNS rebinding.
  - `GET /healthz` checks process liveness only (does not touch the DB). `GET /v0/beads/ready?limit=1` checks readiness (HTTP 200 vs 503).
  - **No built-in TLS**: credentials and issue bodies travel in plaintext unless wrapped by a TLS-terminating proxy or trusted private network.
  - **No hooks**: `bd serve` does not run `on_update` or other mutation hooks.
  - **Caller-asserted actor**: `actor` in HTTP requests is audit metadata only, not authenticated identity.
  - **Destructive endpoint**: `POST /v0/beads/issues:sweep` deletes closed beads in bulk and cannot be undone.
- `bd connect` verifies the server handshake and attaches a workspace to `bd serve` over HTTP. It stores credentials outside git via `BEADS_HTTP_TOKEN` (scoped as `host[:port]=value`), `BEADS_HTTP_TOKEN_COMMAND`, or the credentials file.
- `bd dolt` supports a standalone Dolt SQL server (`BEADS_DOLT_PASSWORD`, `BEADS_DOLT_SERVER_TLS`, `BEADS_CREDENTIALS_FILE`).
- `bd reclaim` recovers stale-lease `in_progress` issues (`--older-than`, `--label`, `--assignee`, `--id`). When using one shared Dolt server, all clients share one replica ID (`BEADS_NODE_ID`) or leave it unset.

## Target topology

One dedicated, long-lived (while a swarm runs) SBX sandbox hosts the coordination plane. Worker sandboxes are ephemeral and never communicate directly with each other or with the host Dolt database.

```mermaid
flowchart LR
    subgraph Host["Host (trusted control plane)"]
        Log["sbx policy log --json<br/>(persistent audit)"]
        Vol["SBX local volume<br/>(Dolt data + event log)"]
        Broker["GitHub App delivery broker<br/>(holds .pem off workers)"]
        CI["CI / check runners<br/>(deterministic)"]
    end

    subgraph Coord["Coordinator sandbox (isolated, detached)"]
        Proxy["Auth & TLS proxy<br/>(per-task tokens, rate/size limits,<br/>blocks issues:sweep)"]
        Board["Message-board service<br/>(append-only events, task threads)"]
        BD["bd serve + Dolt SQL<br/>(loopback only inside guest)"]
    end

    subgraph Workers["Ephemeral worker sandboxes (~10x)"]
        W1["codex worker"]
        W2["claude worker"]
        W3["future agy worker"]
    end

    W1 -->|"HTTPS allowlist only"| Proxy
    W2 -->|"HTTPS allowlist only"| Proxy
    W3 -->|"HTTPS allowlist only"| Proxy
    Proxy --> BD
    Proxy --> Board
    Coord --- Vol
    Broker -->|"service token"| Proxy
    CI -->|"status events"| Proxy
    Host -.->|"policy audit"| Log
```

Component placement:

- **Dolt SQL + `bd serve` (inside coordinator sandbox)**: Binds to `127.0.0.1` only inside the coordinator guest. Persists database state on an attached SBX `volume@1` block volume.
- **Coordinator proxy / message-board service (inside coordinator sandbox)**: Terminates TLS (or sits behind the isolated transport), verifies per-task bearer tokens, enforces route/rate/size limits, blocks `POST /v0/beads/issues:sweep`, injects the real `actor` identity from the token (overwriting any caller-asserted `actor`), and serves the lightweight message-board API.
- **Ephemeral worker sandboxes**: Each worker starts from a reviewed repo revision with no host workspace mount, no `.pem` key, and no direct route to Dolt SQL or other workers.
- **Host / broker**: Runs `sbx policy log --json`, manages sandbox lifecycles, hosts the GitHub App delivery broker (see `docs/designs/sandbox-isolation.md#guest-signing-key-boundary`), and exposes no coordination port on `0.0.0.0` or the LAN.

## Network isolation boundary and trust model

### Egress allowlisting

- Keep `default-deny-all` enabled on all worker sandboxes.
- Each worker receives only the egress rules required for its task:
  - Coordinator endpoint (single hostname/port, HTTPS, `--method` and `--path` scoped if plaintext or decrypted).
  - Model provider API endpoint required by that agent (`codex`, `claude`, or `agy`).
  - No direct worker-to-worker network routes.
  - No direct worker access to the Dolt SQL port (3306/3307 or configured port).
  - No direct worker access to `github.com` when the GitHub App delivery broker owns push/PR creation.
- Coordinator sandbox egress is deny-by-default. It does not need access to model provider APIs or general internet hosts.
- Do **not** publish coordinator ports on a LAN IP. If host-side tools (broker, CLI operator, CI bridge) must reach the coordinator, bind `sbx port publish` strictly to `127.0.0.1`.

### Transport and reachability (verified on `SBX 0.57.0`, `2026-12-23`)

`SBX 0.57.0` does not expose a native sandbox-to-sandbox bridge network CLI (`sbx network`).
Live ephemeral probes verified that host-loopback relay works without exposing a LAN port:

1. **Publishing the coordinator port on host loopback**: `sbx port publish <sandbox> 127.0.0.1:<port>:<port>/tcp4` binds strictly to host `127.0.0.1` and returned `HTTP 200` from the host.
2. **Proxy normalization of `host.docker.internal`**: Inside a worker guest, `host.docker.internal` resolves to `fe80::1`, and the SBX proxy normalizes `host.docker.internal:<port>` to **`localhost:<port>`** during policy evaluation (both `forward` and `transparent` proxy paths).
   - Allowing `host.docker.internal:<port>` **failed** (`HTTP 403` via forward proxy, empty reply / exit `52` with `--noproxy "*"`). Policy logs recorded `"host": "localhost:<port>"`.
   - Allowing `localhost:<port>` (`sbx policy allow network --sandbox <worker> localhost:<port>`) **succeeded**: `curl http://host.docker.internal:<port>/` returned `HTTP 200` through both the forward proxy and `--noproxy "*"` transparent proxy.
3. **Isolation checks**:
   - Guest `http://localhost:<port>/` failed with exit `7` (does not reach host loopback).
   - Unallowlisted host loopback port `http://host.docker.internal:22/` returned `HTTP 403` and was logged as blocked under `"host": "localhost:22"`.
   - Because SBX policy normalizes the host-gateway target to `localhost:<port>`, scope each coordinator service to a dedicated fixed port and enforce bearer-token authentication and TLS at the coordinator proxy.

Single-coordinator-sandbox topology (`dolt` + `bd serve` inside one detached coordinator sandbox) does **not** block single-sandbox embedded-Dolt workflows.
For OpenShell `0.1.12` guests, expose the coordinator HTTP service via `openshell service expose <coord> <port> [service]` (choosing `--authorization-mode strip|bearer-passthrough`) and allow only that endpoint via `openshell policy update`.

### Two-guest probe (`2026-12-23`)

One run used two disposable `shell` sandboxes without a host workspace: `probe-coord` and `probe-worker`.

```sh
sbx create shell --name probe-coord
sbx create shell --name probe-worker
sbx exec probe-coord sh -c 'mkdir -p /tmp/srv && cd /tmp/srv && echo coord-ok > marker && nohup python3 -m http.server 18765 >/tmp/srv.log 2>&1 &'
sbx port publish probe-coord 127.0.0.1:18765:18765/tcp4
sbx exec probe-worker curl http://host.docker.internal:18765/marker
sbx policy allow network --sandbox probe-worker localhost:18765
sbx exec probe-worker curl http://host.docker.internal:18765/marker
sbx rm --force probe-coord probe-worker
```

| Check | Result |
| --- | --- |
| Host listener | `127.0.0.1:18765` only (`ss -ltn`) |
| Worker before the rule, forward proxy | `HTTP 403` |
| Worker before the rule, `--noproxy '*'` | Empty reply (`curl` exit `52`) |
| Worker after the rule, both proxy paths | `HTTP 200` with the marker from `probe-coord` |
| Worker to host port `22` after the rule | `HTTP 403` |
| After removal | No listener on the host |

The probe used plain HTTP without a token. It does not prove TLS, authentication or LAN unreachability.

Remaining checks for any chosen transport:

- A device on the host LAN cannot reach the coordinator port.
- Network failures fail closed (drop traffic, never fall back to direct host access).

### Per-task scoping and authentication

- Issue one short-lived, opaque bearer token per worker task (and separate service tokens for deterministic flows such as CI status posting and the delivery broker).
- Map each token on the coordinator side to:
  - `actor` (immutable identity written to Beads and message-board logs).
  - `task_id` / allowed Beads issue IDs or label partition.
  - `role` (`worker`, `reviewer`, `broker`, `ci`, `operator`).
  - Expiration time (`exp`) tied to the task lease TTL.
- Rotate tokens using a file-backed token list or atomic coordinator reload. Revoke a worker's token immediately when its task ends or its sandbox is removed.
- Reject `POST /v0/beads/issues:sweep` for all non-operator roles.
- Never allow workers to hold the raw `bd serve` `--auth-token-file` token or `BEADS_DOLT_PASSWORD`.

### Rate and size limits

Apply limits at the coordinator proxy per token:

- Maximum request body size (for example, 64 KiB per message-board post, 256 KiB per issue update `[OPEN]`).
- Maximum message rate per worker (for example, burst 10, sustained 1 req/s `[OPEN]`).
- Maximum open/claimed issues per worker token (default 1 for single-task workers).
- Maximum total message retention per task thread to bound `volume@1` disk growth.

### Prompt-injection defense (untrusted peer messages)

Treat every message-board post, Beads comment, issue body, and peer-supplied status string as **untrusted input**:

- Never execute peer message content as shell commands, flags, URLs, or template syntax.
- Wrap peer messages in explicit untrusted-data delimiters when feeding them into agent prompts.
- Separate control signals (structured enums such as `ready`, `blocked`, `needs_review`, `merged`) from free-form text bodies. Deterministic transitions read only validated control fields from authorized roles.
- Prevent workers from minting approvals, changing branch rulesets, closing issues outside their scope, or escalating their own role via message text.
- Require independent verification (CI checks and non-author review) before any merge, regardless of peer claims on the board.

## Mixing deterministic flows and agentic workers

Use the shared Beads backlog for authoritative task state and leases, and the message board for ephemeral coordination notes (handoffs, blocker questions, status updates).

| Actor | Type | Allowed actions | Auth role |
| --- | --- | --- | --- |
| `codex` worker | Agentic | Read ready/assigned task, claim within scope, post heartbeat and handoff messages, request delivery/review | `worker` |
| `claude` worker | Agentic | Same as `codex` worker | `worker` |
| Future `agy` worker | Agentic | Same as `codex` worker (blocked until upstream AGY issues are fixed) | `worker` |
| CI / check runner | Deterministic | Read commit/PR metadata, run checks, post structured pass/fail state and artifact links | `ci` |
| GitHub App delivery broker | Deterministic | Receive signed-off diff/branch request, push via GitHub App token, open PR, post PR URL | `broker` |
| State-transition / reaper job | Deterministic | Reclaim expired leases (`bd reclaim`), advance gates when deterministic conditions pass | `operator` or scoped `reaper` |
| Human operator | Human | Approve merges, override gates, rotate credentials, sweep closed beads | `operator` |

Workflow contract:

1. **Authoritative state lives in Beads**: Claims, leases, dependencies, gates, and closure live in Dolt/`bd serve`. Message-board posts are advisory only and never override Beads state.
2. **Deterministic transitions stay outside agents**: Moving an issue to `checks_passed`, opening a PR via the GitHub App, or merging a PR is executed by deterministic services after validating the real upstream state.
3. **One claim per worker by default**: Workers do not run broad `bd ready --claim` across unfiltered queues. They claim only eligible issues matching their task scope and project rules.
4. **Structured handoffs**: When a worker finishes, it posts a structured handoff (branch/commit SHA, test command summary, unresolved risks) to the task thread and transitions its Beads issue to review.

## Failure handling, audit, and recovery

### Failure handling

- **Worker crash or hang**: Worker lease expires without `bd heartbeat`. The deterministic reaper runs `bd reclaim --older-than <grace> --label <partition>` to return the issue to ready state. The coordinator revokes the old worker token before issuing a new one.
- **Coordinator unavailable**: Workers fail closed. They retry bounded idempotent reads with backoff and stop before mutating external state. They do not fall back to local files, direct Dolt SQL, or unauthenticated endpoints.
- **Dolt SQL error while `bd serve` is alive**: Monitor `GET /v0/beads/ready?limit=1` (not only `GET /healthz`). Alert on HTTP 503 and pause new worker launches until readiness returns.
- **Proxy or volume full**: Coordinator rejects new writes with HTTP 507/429 and alerts the operator. Existing audit logs remain readable on the host.
- **Misbehaving worker**: Operator revokes the worker token and runs `sbx rm --force <worker>`. All future requests fail immediately.

### Audit and observability

Maintain two independent, host-verifiable audit streams:

1. **Host-side SBX egress log**: Collect `sbx policy log <sandbox> --json` for the coordinator and every worker before and after teardown. As verified in [sandbox isolation design](sandbox-isolation.md), SBX retains these logs after `sbx rm --force` with paths and query strings redacted.
2. **Coordinator append-only event log**: Write structured JSONL records on the coordinator volume (and periodically snapshot to the host) containing timestamp, authenticated `actor`, `role`, `task_id`, action/route, HTTP status, payload byte count, latency, and rate-limit decisions. Do **not** log bearer tokens or raw secrets.

Keep `bd provenance` (or equivalent append-only event records) linked to task IDs and originating prompt hashes so authorization and provenance remain VCS-agnostic.

### Restart and recovery

- **Coordinator restart**: Stop admitting new workers, restart the detached coordinator sandbox reattaching the same `volume@1` block volume, wait for `GET /v0/beads/ready?limit=1` to return HTTP 200, then resume worker dispatch.
- **Volume backup and restore**: Because SBX local `volume@1` storage is single-host and not replicated, schedule periodic `bd backup` / JSONL exports to a host directory outside any worker mount. Test restore into a fresh coordinator volume before relying on it.
- **Post-crash reconciliation**: After a host or daemon restart, run `bd reclaim` for expired leases, cross-check active sandbox names (`sbx ls`) against open leases, and inspect `sbx policy log --json` for unexpected blocked destinations.

## Open questions and `[UNVERIFIED]` items for ~10x parallel scale

Verified on `2026-12-22`–`2026-12-23`:

- **Verified — `bd 1.3.2` vs `1.4.2` parity**: All project pins are now `1.4.2`. `bd connect` is absent in `1.3.2` and present in `1.4.2`. All `bd serve` flags match (`1.4.2` adds `--large-apply-ceiling`).
- **Verified — Embedded Dolt atomic arbitration**: 10 concurrent local claims on one issue yielded `1 WIN`, `9 LOSE` in `5.80 s`. Single-sandbox embedded-Dolt workflows are not blocked.
- **Verified — SBX `0.57.0` loopback transport**: `sbx port publish <coord> 127.0.0.1:<port>:<port>/tcp4` paired with `sbx policy allow network --sandbox <worker> localhost:<port>` allows `http://host.docker.internal:<port>/` (`HTTP 200` via forward and transparent proxies) while blocking unallowlisted host port `22` (`HTTP 403`) and guest `localhost:<port>` (exit `7`).
- **Verified — SBX `0.57.0` TLS/hostname limits**: All three gaps are confirmed verbatim in `sbx policy --help`, and `sbx settings ls --json` has no TLS-decryption toggle. A TLS-terminating/mTLS coordinator proxy or dedicated port isolation is required.

Still `[UNVERIFIED]` or `[OPEN]`:

- `[UNVERIFIED]` **Dolt/`bd serve` concurrency at ~10 workers**: Blocked until the `dolt` binary is available on the host or via the `dolt` SBX kit (`dotfiles-8sv.9`). Benchmark concurrent HTTP claims, heartbeats, comments, and reads from 10 parallel workers against one `dolt sql-server` + `bd serve`.
- `[UNVERIFIED]` **Host resource footprint at ~10x parallel**: Measure CPU, RAM, disk I/O, and cold/warm start times for 1 coordinator + 10 concurrent worker sandboxes (single warm SBX create was measured at `4.97 s`).
- `[UNVERIFIED]` **`volume@1` sizing and growth**: Determine whether the 512 MiB default sparse volume limit holds Dolt history plus message-board logs across repeated 10-worker swarms, or declare a larger explicit size.
- `[UNVERIFIED]` **End-to-end LAN unreachability and fail-closed probe**: Confirm from a separate LAN host that the loopback-published coordinator port is unreachable.
- `[OPEN]` **Message-board retention and compaction**: Decide how long free-form task messages stay on the coordinator volume before archival or pruning.
- `[OPEN]` **Backup cadence and storage target**: Decide how often `bd backup` / JSONL snapshots run and where the host stores them.
- `[OPEN]` **Exact rate/size limits**: Confirm default payload size and requests-per-second caps per worker token after the first benchmark run.
- `[OPEN]` **Future AGY worker onboarding**: Keep AGY in the topology as a planned worker type until upstream login, file-binding, and file-copying issues are resolved.
