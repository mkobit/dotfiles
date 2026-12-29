# GitHub App identity and token brokerage for sandboxes

This document defines a runtime-neutral design for using the existing GitHub App across autonomous coding sandboxes.
It supports **SBX `0.57.0`** as the primary runtime and **OpenShell `0.1.12`** as the reference runtime.
See [sandbox isolation design](sandbox-isolation.md) for the threat model, runtime selection rubric, and signing boundary decision.

Status markers used in this document match [sandbox isolation design](sandbox-isolation.md):

- `[⚠️ UNVERIFIED]`: Not yet verified on the pinned runtime version (`OpenShell 0.1.12` or `SBX 0.57.0`).
- `[⏳ ACK]`: Known limitation or open decision that waits for user input.
- Unmarked statements are directly observed in this repository or its recorded probes.

## Goals and non-goals

Goals:

- Reuse the existing GitHub App (`~/.config/github-apps/mkobit-agent-dev.pem` and `~/.config/github-apps/mkobit-agent-dev.json`) for both SBX and OpenShell.
- Keep the App private key (`.pem`) and all human signing keys outside every worker guest.
- Give worker guests GitHub-managed `Verified` commit signatures through the App identity.
- Separate authoring permissions from merge approval and merge execution.
- Record VCS-agnostic provenance metadata separately from the commit signature.

Non-goals:

- Do not use a host-side SSH or GPG commit-signing relay.
- Do not copy `~/.config/github-apps/mkobit-agent-dev.pem` or any human private key into a worker guest.
- Do not delete any OpenShell scripts, policies, or `agent-workflows` skills until the user approves deletion explicitly.

## Existing repository artifacts

The repository already contains metadata templating, host token minting, OpenShell enrollment, and profile generation for the GitHub App:

- Metadata file template: [`private_mkobit-agent-dev.json.tmpl`](../../src/chezmoi/dot_config/private_github-apps/private_mkobit-agent-dev.json.tmpl).
  On the host, `~/.config/github-apps/mkobit-agent-dev.json` (mode `0600`) contains only four non-secret fields: `client_id`, `installation_id`, `key_file`, and `secret_name`.
- Private key file: `~/.config/github-apps/mkobit-agent-dev.pem` (mode `0600`, owner-only, outside the source tree).
  This design never reads, prints, copies, or commits its contents.
- Host token mint helper: [`executable_github-app-mint-token`](../../src/chezmoi/dot_local/bin/executable_github-app-mint-token).
  Chezmoi deploys the helper without a condition, but deploys its metadata file only on a WSL MicroVM host with `openshell.github_app.enabled` set ([`.chezmoiignore.tmpl`](../../src/chezmoi/.chezmoiignore.tmpl)). SBX use needs the same opt-in or a `--config` path.
  It validates owner-only `0600` non-symlink permissions on `key_file`, signs a short-lived RS256 App JWT in memory via `openssl`, requires `--repo` or `--repo-id` (never omitting `repository_ids`), enforces `--profile read` or `--profile author`, and prints only the `ghs_...` installation token to stdout.
- OpenShell enrollment script: `src/chezmoi/dot_local/bin/executable_openshell-enroll-github-app.tmpl` (retired and removed; use native `openshell secret` commands on the host when managing `github-app-key` in the local `openshell-microvm` Gateway).
- OpenShell profile generator: `src/openshell/tools/github-delivery-profile.py` (retired and removed after GitHub App API verification).
  It rendered per-repository endpoint allowlists and configured `github_app_installation` refresh material (`client_id`, `installation_id`, `private_key`, `repository_ids`, `permissions`) with `refresh_before: "300s"` and `max_lifetime: "3600s"`.
- Integration tests: [`test_github_app_mint_token.py`](../../tests/integration/git/test_github_app_mint_token.py) and [`test_openshell_github_app_init.py`](../../tests/integration/sandboxes/test_openshell_github_app_init.py) (`test_openshell_guest_delivery.py` was retired with the delivery wrapper).
- Operational guide: [OpenShell host bootstrap — Enroll a GitHub App key](../openshell-bootstrap.md#enroll-a-github-app-key).

## Runtime-neutral architecture

The architecture separates **key custody**, **token brokerage**, and **worker execution** into three boundaries.
No runtime-specific detail leaks into the GitHub App identity or the repository ruleset model.

```mermaid
flowchart LR
    subgraph Custody["Host key custody (trusted)"]
        PEM["mkobit-agent-dev.pem (mode 0600)"]
        META["mkobit-agent-dev.json (client_id, installation_id, key_file, secret_name)"]
    end

    subgraph Broker["Token broker (outside worker guests)"]
        AUTH["Sign RS256 App JWT"]
        MINT["POST /app/installations/{id}/access_tokens"]
        SCOPE["Scope to repository_ids + minimal permissions"]
    end

    subgraph GitHub["GitHub API and rulesets"]
        TOKEN["Installation token (<= 1 h TTL)"]
        RULES["Branch rulesets (non-author review, CI checks, no bypass)"]
    end

    subgraph Worker["Disposable worker guest (untrusted)"]
        SBX["SBX 0.57.0 (primary)"]
        OS["OpenShell 0.1.12 (reference)"]
    end

    PEM --> AUTH
    META --> AUTH
    AUTH --> MINT
    SCOPE --> MINT
    MINT --> TOKEN
    TOKEN -->|"Short-lived scoped token or proxy placeholder"| SBX
    TOKEN -->|"Gateway proxy placeholder"| OS
    SBX -->|"Authoring only: branches, commits, PRs"| RULES
    OS -->|"Authoring only: branches, commits, PRs"| RULES
```

Boundary rules:

1. **Key custody**: Only the trusted host stores `~/.config/github-apps/mkobit-agent-dev.pem` (mode `0600`).
   Optional future improvement: move key custody to a dedicated broker service or VM with no worker access.
2. **Token broker**: Only the broker reads `mkobit-agent-dev.pem`, signs short-lived RS256 App JWTs, and calls GitHub's installation token endpoint.
   Worker guests never hold the App JWT or the `.pem` file.
3. **Worker guest**: Each disposable task guest receives only the minimal access required for one repository and one task.
   On teardown, the guest is deleted and any in-guest token expires automatically (or is revoked explicitly).

### Adapter comparison by runtime

| Concern | SBX `0.57.0` (primary) | OpenShell `0.1.12` (reference) |
| --- | --- | --- |
| Where `.pem` lives | Host (`~/.config/github-apps/mkobit-agent-dev.pem`, mode `0600`). Never copied into guests. | Host file plus `openshell-microvm` Gateway workspace secret (`github-app-key`). |
| Broker implementation | Host-side `github-app-mint-token` CLI bound through `sbx secret set github --sandbox <name> --command '<abs-path> --repo <owner/repo> --profile <read\|author>' --refresh 55m` (verified `2026-12-22`). | Built-in Gateway `github_app_installation` refresh strategy (verified in the `2026-12-08` pilot; see [OpenShell bootstrap](../openshell-bootstrap.md#pilot-evidence)). |
| What the worker guest sees | Proxy placeholder (`GH_TOKEN=gho_sbxproxy...`, 40 chars); zero `ghs_` tokens in `env`. Host proxy injects the scoped installation token on `api.github.com` (verified `2026-12-22`). | OpenShell placeholder env var (`GITHUB_TOKEN`); Gateway substitutes the bearer token on allowed endpoints. |
| Network egress enforcement | Domain-only (`github.com`, `api.github.com`) via `com.docker.sandbox/network-policy@1`. Token scope is the primary per-repo guard. | L7 host, path, HTTP method, and binary path allowlists (`enforcement: enforce`), plus token scope. |
| Persistent denial logs after teardown | Yes (`sbx policy log <name> --json` persists after `sbx rm --force`). | No (`logs --source sandbox` returns `sandbox not found` after delete). |
| GitHub App `Verified` commit path | Create commits via GitHub REST/GraphQL API (git data or contents API) so GitHub signs as the App identity (verified `2026-12-22`). | `[⚠️ UNVERIFIED]` Same API commit path, or signed-commit push path tested in [OpenShell bootstrap](../openshell-bootstrap.md#pilot-evidence). |

### Why SBX needs an external broker

In the `2026-12-21` probe documented in [sandbox isolation design](sandbox-isolation.md#verification-methodology), `sbx 0.57.0` `sbx secret` does not implement a native `github_app_installation` token-refresh strategy or SSH-agent proxy, but it supports host-side dynamic command secrets (`sbx secret set <service> --sandbox <name> --command '<abs-path> ...' --refresh 55m`).
Therefore, for SBX:

- Option 1 (implemented and verified `2026-12-22`): Use the host-side `github-app-mint-token` helper (`~/.local/bin/github-app-mint-token`) with `sbx secret set github --sandbox <name> --command '<abs-path> --repo <owner/repo> --profile <read|author>' --refresh 55m`.
  The helper runs on the host from an isolated temporary directory outside sandbox mounts, mints a single-repository installation token (`repository_ids=[id]`, minimal permissions), and prints only the `ghs_...` token to stdout for the SBX host proxy.
- Option 2 (deferred): Track upstream SBX support for native GitHub App token refresh so custom host brokerage can be removed later.

### Live SBX `0.57.0` probe evidence (`2026-12-22`)

Verified on `sbx v0.57.0` (`9d19048e5ee8fb0caeefbb564ec858260a6ce6dc`) with a disposable `shell` sandbox (`probe-gh-token`, workspace `/tmp/sbx-probe-gh-token` outside the helper path):

1. **Secret binding**: `sbx secret set github --sandbox probe-gh-token --command '<abs-path> --repo mkobit/dotfiles --profile read' --refresh 55m` resolved the command on the host and stored the sandbox-scoped command secret (`Saved command secret github (probe-gh-token)`).
2. **No real token in guest environment**: Inside `probe-gh-token`, `env | grep -c ghs_` returned `0`. The guest saw only the 40-character proxy placeholder `GH_TOKEN=gho_sbxproxy...`.
3. **Proxy-injected authenticated read**: `curl -fsS https://api.github.com/repos/mkobit/dotfiles` returned `HTTP/1.1 200 OK` with `X-Ratelimit-Limit: 5000` (authenticated installation quota) and `full_name: mkobit/dotfiles` (`id: 38346945`).
4. **Repository scoping verified**: `curl -fsS https://api.github.com/installation/repositories` returned `HTTP/1.1 200 OK` with `X-Ratelimit-Limit: 5000`, `total_count: 1`, and `repos: ['mkobit/dotfiles']`.
5. **Privilege boundaries verified**: `curl -sS https://api.github.com/user` and `curl -sS https://api.github.com/repos/mkobit/dotfiles/hooks` (requiring `repository_hooks=read` / administration) both returned `HTTP/1.1 403 Forbidden` (`Resource not accessible by integration`).
6. **Cleanup**: Removed sandbox and secret (`sbx rm --force probe-gh-token && sbx secret rm github --sandbox probe-gh-token -f`) and verified `sbx secret ls` no longer lists `probe-gh-token`.

## Separation of authoring and merge permissions

The GitHub App identity is an **author**. It never approves its own pull requests.
It may merge its own pull request only when the task prompt permits it (decided `2026-12-24`, for personal repositories).

| Case | Identity | Token profile | Control |
| --- | --- | --- | --- |
| Read | GitHub App | `read` | The token has no write permission. |
| Write a PR | GitHub App | `author` | The prompt says not to merge. The token does not enforce this. |
| Write and merge a PR | GitHub App | `author` | The prompt permits the merge. Rulesets must require a pull request and passing checks. |

GitHub uses `contents: write` for both a push and a merge, so the two write cases have the same token.
There is no second App and no merge broker.
Permit a merge only in a repository with required checks. If no requirement blocks the pull request, `gh pr merge --auto` merges it immediately, also when a check that is not required fails ([gh source](https://github.com/cli/cli/blob/v2.107.0/pkg/cmd/pr/merge/merge.go#L826)).
Auto-merge by an author token on its own pull request is `[⚠️ UNVERIFIED]`.

### Authoring permissions (worker tasks)

Grant only the minimal installation-token permissions needed for a worker task:

| Permission | Level | Allowed actions |
| --- | --- | --- |
| `contents` | `write` | Read repo, create/update feature branches, create commits via GitHub API (or push to non-default branches). |
| `pull_requests` | `write` | Open draft pull requests, update PR body/title, mark a PR ready for review when authorized. |
| `checks` | `read` | Read CI check runs and status results for the task branch. |
| `metadata` | `read` | Implicit baseline required by GitHub Apps for repository metadata. |

Do **not** grant `administration`, `workflows` (unless a specific task explicitly requires workflow edits), `members`, or organization-wide write permissions to worker installation tokens.

### Commit signatures

GitHub automatically marks commits created through the GitHub API (for example, the Contents API or Git Data API) or squashed/merged on GitHub as **`Verified`** under the GitHub App bot identity (`<app-slug>[bot]`).
This removes the need to place any `.pem` key, SSH signing key, or GPG signing key inside a worker guest.

If a worker uses `git commit` locally inside the guest before pushing, local Git commits are unsigned unless pushed through the API commit path.
Treat unsigned local commits in the guest as draft work only; publish final branch commits through the App's GitHub API commit path when GitHub-managed `Verified` signatures are required.
See [GitHub commit signature verification docs](https://docs.github.com/en/authentication/managing-commit-signature-verification/about-commit-signature-verification).

### Merge approval and merge gate

Use **GitHub branch rulesets** to limit what a worker can do with a valid authoring installation token.
The `mkobit/dotfiles` default-branch rulesets (`28133808` and `7471743`, read on `2026-12-23`) have these settings ([ruleset API](https://docs.github.com/en/rest/repos/rules#get-a-repository-ruleset)):

- Require pull requests, with squash merge only.
- Require CI status checks (ruleset `28133808`).
- Block force pushes and branch deletions.
- Have **no bypass actors** (neither the GitHub App nor a human).
- Require **zero approving reviews** and do not dismiss stale approvals. This is intentional, so that solo human pull requests and Renovate auto-merge are not blocked (Beads `dotfiles-8sv.1`).
- Ruleset `28133808` also sets `require_extra_approval_for_unattributed_changes`.

Therefore, do not rely on a required non-author review to stop a worker merge.
In an earlier probe, an `mkobit-agent-dev` self-merge returned `HTTP 405`.
That result does not prove a control, because the checks of the new pull request were possibly not complete (Beads `dotfiles-8sv.18`).
For a repository that needs enforced merge separation, require at least one approving review from an identity other than the PR author.

The retired OpenShell helper used a different control:

- It kept merge routes disabled in worker profiles by default.
  The retired `src/openshell/tools/github-delivery-profile.py` omitted `PUT /repos/{repo}/pulls/{merge_pr}/merge` and the `markPullRequestReadyForReview` GraphQL mutation unless `--merge-pr <number>` was passed explicitly.

For automated merging, use GitHub auto-merge under the rulesets. A repository that needs enforced separation is future work (Beads `dotfiles-8sv.18`).

## Token minting, scoping, rotation, and revocation

### Token minting outside worker guests

The broker follows GitHub's standard installation token flow ([Authenticating as a GitHub App installation](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/authenticating-as-a-github-app-installation)):

1. Read `client_id` and `installation_id` from `~/.config/github-apps/mkobit-agent-dev.json` (non-secret metadata).
2. Read the RSA private key from `key_file` (`~/.config/github-apps/mkobit-agent-dev.pem`, verified regular file, owned by current user, mode `0600`).
3. Create a short-lived App JWT (maximum 10 minutes validity, signed with RS256). Never send this JWT to any worker guest.
4. Send `POST https://api.github.com/app/installations/{installation_id}/access_tokens` with an explicit JSON body restricting both `repository_ids` and `permissions`.
5. Deliver only the resulting installation token (`ghs_...`, maximum 1 hour TTL) to the worker's proxy slot or ephemeral runtime environment.

### Per-repository minimal scoping

Every minted token must specify:

- `repository_ids`: an array containing **only the single target repository ID** for the task (never omit this field, because omitting it grants access to every installed repository).
- `permissions`: the explicit minimal subset (`{"checks":"read","contents":"write","pull_requests":"write"}` for authoring, or `{"contents":"read","checks":"read"}` for read-only tasks).

This scoping is mandatory on SBX because SBX `0.57.0` network egress rules are domain-only (`github.com`, `api.github.com`).
On OpenShell `0.1.12`, it acts as defense in depth alongside L7 path and HTTP method rules.

### Rotation and lifetime

- **Installation tokens**: Expire automatically after **1 hour** (GitHub maximum).
  OpenShell's `github_app_installation` profile refreshes 5 minutes before expiry (`refresh_before: "300s"`, `max_lifetime: "3600s"`).
  An SBX broker should follow the same policy: mint per task, refresh only if the task outlives 55 minutes, and stop refreshing once the task terminates.
- **App private key (`.pem`)**:
  1. Generate a new private key in the GitHub App settings page.
  2. Store the new key in the password manager and write it to an owner-only file (`0600`).
  3. On OpenShell, update the `github-app-key` workspace secret using native `openshell secret` commands and then run `openshell provider refresh rotate` for each writer provider.
  4. On SBX, point `~/.config/github-apps/mkobit-agent-dev.json` (via chezmoi) at the new key file so subsequent `sbx secret` refreshes mint with the new key.
  5. Confirm a fresh test token mint succeeds.
  6. Delete the old private key in GitHub App settings ([Managing private keys for GitHub Apps](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/managing-private-keys-for-github-apps)).

### Revocation and incident response

Use the narrowest control first, escalating if key exposure is suspected:

1. **Single task or runaway worker**: Stop and remove the sandbox (`sbx rm --force <name>` or `openshell sandbox delete <name>`).
   Revoke its active installation token with `DELETE /installation/token` if the broker retained it.
2. **Compromised single repository**: Remove that repository from the App installation in GitHub settings.
3. **Suspected `.pem` exposure**: Immediately delete the compromised private key in GitHub App settings, generate a replacement key, rotate the broker/Gateway secret, and inspect `sbx policy log <name> --json` and GitHub App audit logs.

Note: Keep `~/.config/github-apps/mkobit-agent-dev.pem` out of Git, container images, sandbox workspaces, and logs.

## VCS-agnostic provenance metadata

Separate two distinct questions:

- **Who created the commit bytes?** Answered by the **commit signature** (GitHub App bot identity, `Verified` on GitHub).
- **Who authorized the work and why?** Answered by **VCS-agnostic provenance metadata** stored independently of Git's signature header.

This separation ensures provenance remains intact if the repository or workflow moves off Git.

### Required provenance fields

Attach these fields to the task record (for example, Beads issue comment/metadata), the pull request body, and (optionally) a commit trailer or structured sidecar record:

| Field | Description | Example |
| --- | --- | --- |
| `prompt_ref` | Reference or SHA-256 hash of the originating trusted prompt or task spec. | `sha256:9f86d0...` or task-store URI |
| `issue_id` | Beads issue ID tracking the authorized unit of work. | `cz-skl-n00` |
| `base_revision` | Full reviewed base revision ID used to start the sandbox. | 40-char commit SHA (or future VCS ID) |
| `runtime` | Sandbox runtime and version that executed the task. | `sbx 0.57.0` or `openshell 0.1.12` |
| `actor_identity` | GitHub App identity (or bot principal) that authored the change. | `<app-slug>[bot]` |
| `approval` | Approving principal, decision, and timestamp (separate from author). | `human:mkobit approved 2026-12-21T20:00:00Z` |
| `policy_log_ref` | Reference to host-side egress-denial log captured for the run. | `sbx policy log <name> --json` artifact |

### Commit trailer convention (optional)

When committing to Git, append minimal trailers so provenance travels with the commit history without coupling the schema to Git:

```text
Provenance-Prompt: sha256:<hex>
Provenance-Issue: <beads-issue-id>
Provenance-Runtime: sbx-0.57.0
```

Never place secrets, raw tokens, private prompt contents, or unredacted environment variables in provenance fields or commit trailers.

## OpenShell scripts and skills retention

**Do not delete any OpenShell scripts, policies, provider profiles, or `agent-workflows` skills until the user approves deletion explicitly.**

This includes:

- `src/chezmoi/dot_config/private_github-apps/private_mkobit-agent-dev.json.tmpl`
- All remaining policies/profiles in `src/openshell/` and all 9 skills under `src/chezmoi/dot_local/share/agent-plugins/marketplace/exact_plugins/exact_agent-workflows/exact_skills/`

Note: `src/openshell/tools/github-delivery-profile.py` and `src/chezmoi/dot_local/bin/executable_openshell-enroll-github-app.tmpl` were subsequently removed with explicit user approval.

See the [phased retirement plan](sandbox-isolation.md#phased-retirement-plan-pending-user-confirmation) in `sandbox-isolation.md`.

## Open questions and verification steps

1. **SBX token broker implementation** (verified `2026-12-22`): Implemented `github-app-mint-token` and verified proxy-injected, single-repo scoped installation tokens through `sbx secret set github --sandbox <name> --command ... --refresh 55m`.
2. **SBX GitHub App API commit verification** (verified `2026-12-22` on SBX `0.57.0`): An end-to-end API commit returned `verification.verified=true` (reason `valid`, author `mkobit-agent-dev[bot]`, committer `web-flow`) with a proxy-scoped author token (Beads `dotfiles-8sv.1`). This result does not apply to OpenShell.
3. **Branch ruleset configuration** (decided `2026-12-23`): No bypass actors and zero required approving reviews are intentional on `mkobit/dotfiles` (see [merge approval and merge gate](#merge-approval-and-merge-gate)). `[⚠️ UNVERIFIED]` This document records no probe in which GitHub rejects a direct push to `main` with an installation token.
4. **Config path naming** (resolved): Both SBX and OpenShell share the runtime-neutral path `~/.config/github-apps/mkobit-agent-dev.json` and `~/.config/github-apps/mkobit-agent-dev.pem`.
5. **Automated merge gate** (decided `2026-12-24`): Agents may enable GitHub auto-merge in personal repositories when the task prompt permits it. No separate merge-only App. The live test with an author token is open (Beads `dotfiles-8sv.24`).
