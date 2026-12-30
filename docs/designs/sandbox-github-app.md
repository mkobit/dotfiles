# GitHub App identity and token brokerage for sandboxes

This document defines a runtime-neutral design for using the existing GitHub App across autonomous coding sandboxes.
It covers **SBX `0.57.0`** and **OpenShell `0.1.12`**.
See [sandbox isolation](sandbox-isolation.md) for the threat and the requirements.

Status markers:

- `[⚠️ UNVERIFIED]`: Not yet verified on the pinned runtime version (`OpenShell 0.1.12` or `SBX 0.57.0`).
- Unmarked statements are directly observed in this repository or its recorded probes.

## Goals and non-goals

Goals:

- Reuse the existing GitHub App (`~/.config/github-apps/mkobit-agent-dev.pem` and `~/.config/github-apps/mkobit-agent-dev.json`) for both SBX and OpenShell.
- Keep the App private key (`.pem`) and all human signing keys outside every worker guest.
- Give worker guests GitHub-managed `Verified` commit signatures through the App identity.
- Separate authoring permissions from merge approval and merge execution.

Non-goals:

- Do not use a host-side SSH or GPG commit-signing relay.
- Do not copy `~/.config/github-apps/mkobit-agent-dev.pem` or any human private key into a worker guest.

## Existing repository artifacts

The repository contains the metadata template and the host token helper for the GitHub App:

- Metadata file template: [`private_mkobit-agent-dev.json.tmpl`](../../src/chezmoi/dot_config/private_github-apps/private_mkobit-agent-dev.json.tmpl).
  On the host, `~/.config/github-apps/mkobit-agent-dev.json` (mode `0600`) contains only four non-secret fields: `client_id`, `installation_id`, `key_file`, and `secret_name`.
- Private key file: `~/.config/github-apps/mkobit-agent-dev.pem` (mode `0600`, owner-only, outside the source tree).
  This design never reads, prints, copies, or commits its contents.
- Host token mint helper: [`executable_github-app-mint-token`](../../src/chezmoi/dot_local/bin/executable_github-app-mint-token).
  Chezmoi deploys the helper without a condition, but deploys its metadata file only on a WSL MicroVM host with `openshell.github_app.enabled` set ([`.chezmoiignore.tmpl`](../../src/chezmoi/.chezmoiignore.tmpl)). SBX use needs the same opt-in or a `--config` path.
  It validates owner-only `0600` non-symlink permissions on `key_file`, signs a short-lived RS256 App JWT in memory via `openssl`, requires `--repo` or `--repo-id` (never omitting `repository_ids`), enforces `--profile read` or `--profile author`, and prints only the `ghs_...` installation token to stdout.
- Integration tests: [`test_github_app_mint_token.py`](../../tests/integration/git/test_github_app_mint_token.py) and [`test_openshell_github_app_init.py`](../../tests/integration/sandboxes/test_openshell_github_app_init.py).
- Setup: [Set up the GitHub App](../openshell-bootstrap.md#set-up-the-github-app).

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
        SBX["SBX 0.57.0"]
        OS["OpenShell 0.1.12"]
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

| Concern | SBX `0.57.0` | OpenShell `0.1.12` |
| --- | --- | --- |
| Where `.pem` lives | Host (`~/.config/github-apps/mkobit-agent-dev.pem`, mode `0600`). Never copied into guests. | The same host file. |
| Broker implementation | Host-side `github-app-mint-token` CLI bound through `sbx secret set github --sandbox <name> --command '<abs-path> --repo <owner/repo> --profile <read\|author>' --refresh 55m` (verified `2026-12-22`). | The same helper mints one token for the task provider. Renew it by hand after one hour (see the [runbook](../openshell-bootstrap.md#start-claude-code-for-a-task)). |
| What the worker guest sees | Proxy placeholder (`GH_TOKEN=gho_sbxproxy...`, 40 chars); zero `ghs_` tokens in `env`. Host proxy injects the scoped installation token on `api.github.com` (verified `2026-12-22`). | OpenShell placeholder env var (`GITHUB_TOKEN`); Gateway substitutes the bearer token on allowed endpoints. |
| Network egress enforcement | Domain-only (`github.com`, `api.github.com`) via `com.docker.sandbox/network-policy@1`. Token scope is the primary per-repo guard. | L7 host, path, HTTP method, and binary path allowlists (`enforcement: enforce`), plus token scope. |
| Persistent denial logs after teardown | Yes (`sbx policy log <name> --json` persists after `sbx rm --force`). | No (`logs --source sandbox` returns `sandbox not found` after delete). |
| GitHub App `Verified` commit path | Create commits via GitHub REST/GraphQL API (git data or contents API) so GitHub signs as the App identity (verified `2026-12-22`). | `[⚠️ UNVERIFIED]` Same API commit path. |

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
  SBX runs the helper again after 55 minutes by default. OpenShell needs a manual renewal.
- **App private key (`.pem`)**:
  1. Generate a new private key in the GitHub App settings page.
  2. Store the new key in the password manager and write it to an owner-only file (`0600`).
  3. Point `~/.config/github-apps/mkobit-agent-dev.json` (via chezmoi) at the new key file so the helper uses the new key.
  4. Confirm a fresh test token mint succeeds.
  5. Delete the old private key in GitHub App settings ([Managing private keys for GitHub Apps](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/managing-private-keys-for-github-apps)).

### Revocation and incident response

Use the narrowest control first, escalating if key exposure is suspected:

1. **Single task or runaway worker**: Stop and remove the sandbox (`sbx rm --force <name>` or `openshell sandbox delete <name>`).
   Revoke its active installation token with `DELETE /installation/token` if the broker retained it.
2. **Compromised single repository**: Remove that repository from the App installation in GitHub settings.
3. **Suspected `.pem` exposure**: Immediately delete the compromised private key in GitHub App settings, generate a replacement key, and inspect `sbx policy log <name> --json` and GitHub App audit logs.

Note: Keep `~/.config/github-apps/mkobit-agent-dev.pem` out of Git, container images, sandbox workspaces, and logs.
