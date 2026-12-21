# OpenShell rollout plan

## Locked sandbox requirements (OpenShell & SBX)

Use native OpenShell and SBX paradigms before adding any custom workaround.

- **Purpose**: Isolate fully autonomous (potentially rogue) agents from the host computer, **block unrestricted internet access** (strict egress allowlisting only), and keep their actions observable.
- **Lifecycle**: Sandboxes are ephemeral (disposable; no long-lived guest state required).
- **Autonomy**: Codex and AGY run fully autonomously inside the sandbox.
- **Guest signing**: Commits are signed by a dedicated signing key inside the guest (target requirement; see [Guest signing key boundary](#guest-signing-key-boundary)).
- **GitHub access**: When allowed, guests can read repos, push, open PRs, and merge on GitHub.
- **Fast tool/skill/plugin ingestion**: Quickly and easily ingest and apply new agentic tools, CLI tools, skills, and agent plugins (such as the Agent Plugins 1.1 spec, or adding, evaluating, and removing tools) into guests so future runs use them immediately.
- **Future**: Agent-to-agent communication via message passing, message boards, or shared whiteboards (no custom code-handover or state-coordination plumbing).
- **Security model**: Define and enforce the isolation boundaries that protect the host so agents can be opened up safely to new communication and chaining methods as they evolve.
- **Soft NFRs**:
  1. Zero or minimal custom scripts.
  2. Minimal personal development skills in chezmoi.
  3. Minimize custom runtime options (prefer native defaults).

### Empirical probes (2026-12-20)

- **Codex `login --with-access-token` with OpenShell placeholder**: Failed (`EXIT=1`, `failed to decode agent identity JWT: invalid agent identity JWT format`). Codex v0.177.4 validates the access token as a JWT during login, so `auth.json` synthesis (currently in `src/openshell/pilots/chezmoi-skills/run.py:55`) remains necessary while OpenShell injects non-JWT env placeholders.
- **SBX `0.56.0` offline validation**: `sbx kit validate --offline ./.sbx/kit` still fails on `v0.56.0` (`v3 source kit and this load path has no kit builder configured`).
- **SBX `0.56.0` worktree source**: `sbx env plan .sbx/sbxenv.yaml --name sbx-probe-056` succeeded from a Git worktree; `sbx env create` from a worktree remains `[⚠️ UNVERIFIED]` because `0.53.0` also passed `plan` before rejecting `create`.
- **`CODEX_HOME=/sandbox/.codex-dispatch` policy writability**: Added to `ENV` in `src/openshell/images/shared/Dockerfile`. Only `src/openshell/policies/chezmoi-skills/task.yaml` grants `read_write` access to `/sandbox/.codex-dispatch`. `github-read-only.yaml`, `github-push.yaml`, and `agy.yaml` do not grant `read_write` access to `/sandbox/.codex-dispatch` (`agy.yaml` keeps `/sandbox` read-only except `/sandbox/.gemini`). Any policy that runs Codex must add `/sandbox/.codex-dispatch` to `filesystem_policy.read_write`.

### Script inventory (no deletions until reviewed)

| Path | Role | Classification |
| --- | --- | --- |
| `src/openshell/tools/sign-commit.py` | Host-side signing relay (`GUEST_SIGNER` shim) | **Retire** in favor of guest-side signing (no host-side signing relay wanted) |
| `src/openshell/tools/sidekick.py` | Zero-network source snapshot launcher and collector | **Retire** (custom code-handover/state-coordination path; prefer native guest clones and message-based coordination) |
| `src/openshell/tools/github-check.py` | Disposable read-only GitHub checkout helper | **Keep or replace** with native `openshell sandbox create` + read-only policy |
| `src/openshell/tools/github-delivery-profile.py` | Renders per-repo GitHub provider profile JSON | **Keep** (narrow profile generator) |
| `src/openshell/tools/task-checkpoint.py` | Validates host task/progress checkpoint JSON | **Retire** (custom state-coordination plumbing; prefer native sessions and message passing) |
| `src/openshell/guest/github-delivery/delivery.py` | Guest Git/Beads delivery runner | **Retire** in favor of native `git` / `gh` / `bd` under scoped policy |
| `src/openshell/guest/github-delivery/github-askpass` | Supplies OpenShell placeholder to Git over HTTPS | **Keep** (minimal 149-byte helper) |
| `src/openshell/pilots/chezmoi-skills/run.py` | Pilot launcher including `auth.json` synthesis | **Keep as reference** until OpenShell supports native Codex auth injection |
| `src/openshell/pilots/chezmoi-skills/setup.sh` | Pilot tool setup script | **Keep with pilot** |

### Personal sandbox skill inventory (no deletions until reviewed)

Under `src/chezmoi/dot_local/share/agent-plugins/marketplace/exact_plugins/exact_agent-workflows/exact_skills/` (all 9 skills):

- `exact_openshell-sandboxes`: keep as the single OpenShell runtime reference (remove host-signer defaults in favor of guest signing).
- `exact_sbx-sandboxes`: keep as the single SBX runtime reference.
- `exact_sbx-orchestrator`, `exact_worker-handoff`, `exact_repo-bootstrap`, `exact_architect-scoping`: candidates to merge into fewer task-focused skills once one sandbox workflow stabilizes.
- `exact_delegating-tasks`: keep; should discover and use whichever delegation or agent-to-agent mechanism is available in the current environment (host or guest).
- `exact_feedback-loop`: keep; runnable inside guests as well as on the host.
- `exact_write-agent-context`: keep; usable inside guests and on the host.

### Guest signing key boundary

- **Selection rule**: Use a dedicated, passphrase-free signing-only subkey inside the ephemeral guest (`sec#` GPG Ed25519 subkey per [`.sbx/README.md`](../../.sbx/README.md) or a dedicated SSH signing key), never the primary key or normal workstation key. Do not use a host-side signing relay as a fallback.
- **Failure modes**: Expired or revoked subkey (must fail fast in preflight), unexpected passphrase prompt in headless runs (`--batch --pinentry-mode error` for GPG), and key leakage into Git state or logs (copy only via native transfer outside the workspace; never log key contents).
- **Status**: `[⚠️ UNVERIFIED]` on OpenShell.

### AGY shell boundary

- **Known failure**: Autonomous AGY shell commands failed opening `/dev/ptmx` inside OpenShell (see [section 4](#4-verify-skills-and-subagents-in-coding-tasks)).
- **Fallback**: Use AGY native file tools with host-run Git/checks, or run shell-dependent autonomous tasks in Codex or SBX until OpenShell terminal access for AGY is verified (`[⏳ ACK]`).

### Observability path

- **OpenShell**: `openshell -g openshell-microvm sandbox list`, `openshell -g openshell-microvm sandbox exec --no-tty <name> -- git status / git diff`, and `journalctl --user -u openshell-microvm.service`. Native per-request network-denial log inspection remains `[⚠️ UNVERIFIED]`.
- **SBX**: `sbx diagnose --format json`, `sbx env exec --name <name> .sbx/sbxenv.yaml -- git status / git diff`, and host recovery remote `sandbox-<name>`. Native per-request network-denial log inspection remains `[⚠️ UNVERIFIED]`.

## 1. Run repository tasks in the guest

Start one disposable guest per task from a reviewed commit in one repository.
Give the guest its project tools, writable workspace, and approved providers.
Attach a short-lived, fine-grained GitHub PAT configured for that repository.
Use OpenShell policies to allow the Git and GitHub API requests that the task needs.
The guest checks out the code, changes it, runs project checks, and creates a commit.

Sign commits directly inside the guest with a dedicated signing-only subkey (see [Guest signing key boundary](#guest-signing-key-boundary)). Do not use a host-side signing relay.
When the policy and repository rules permit publication, the guest pushes the signed commit and opens a pull request directly on GitHub.
Return the pull request URL and check results as the task handoff.

Enable guest merge requests for work that the repository permits the guest to merge.
Use GitHub branch rules to require signed commits, checks, and reviews as applicable.
Use a PAT whose account is subject to those rules.
Authorize a merge of the verified PR head and check the scope again if the head changes.
Return the merge commit with the pull request URL and check results when the guest merges.
Use direct guest publication only where GitHub can enforce the required branch and merge rules.
[GitHub rulesets](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/about-rulesets)

Use host bundle collection as the fallback while the provider or publication path is unavailable.
The host checks the base and the allowed paths before reviewing, signing, and publishing the change.
The read-only checkout helper verifies the first stage of provider-backed work.

The chezmoi-skills pilot proved transfer of an empty signed commit from a read-only guest.
Its host signer checked the expected parent and tree before signing, and the launcher verified the signature and commit after transfer.
The pilot passed 111 contract checks and 99 unit tests and removed the temporary guest, provider, and profile.
The dotfiles trial delivered a real code change from a disposable guest through host review, signing, and a draft pull request.
[Host signer (#1171)](https://github.com/mkobit/dotfiles/pull/1171), [Codex pilot (#1177)](https://github.com/mkobit/dotfiles/pull/1177), [Host delivery trial (#1183)](https://github.com/mkobit/dotfiles/pull/1183)

For Beads work, claim one approved issue on the host and start a fresh guest with the repository and issue labels.
Keep the guest until the pull request or fallback result is available.
Record the pull request on the issue from the host.

See the [OpenShell runbook](../openshell-bootstrap.md) for host and guest setup.

## 2. Reuse the shared guest environment

Use the [chezmoi-built guest image](../../src/openshell/images/shared/Dockerfile) for tasks that need the shared plugins, skills, terminal setup, or CLI tools.
The build installs the shared agent configuration under `/sandbox`.
Codex receives native subagent roles from the [agent catalog](../../src/chezmoi/.chezmoidata/ai/agents.toml).
Antigravity CLI receives the catalog entries as skills and can load native subagent roles from plugins such as [EGM](../../src/chezmoi/.chezmoidata/ai/plugins/egm.toml).
Keep the image build in this repository until the shared environment needs its own release or ownership.
Keep the chezmoi components selectable for host and guest builds.
Reuse the image when its inputs are unchanged.
If a task changes a chezmoi input or image build file, build a trial image from the task revision and test it in a fresh guest.
Use the trial image only for that task until review is complete.

Select the guest image and base policy for each task.
Gateway providers supply credentials at launch.
Each project declares its tools, setup commands, and additional network access.
Use the project's mise configuration and locked dependencies where available.
Keep project-specific images, policies, and test commands in the repositories that own them.
Keep the project setup and test commands usable from developer checkouts, CI, and OpenShell.
Use the results from a second project before choosing a shared project configuration format.
[Shared environment (#1174)](https://github.com/mkobit/dotfiles/pull/1174), [Project checkout verification (#1175)](https://github.com/mkobit/dotfiles/pull/1175)

Routine Flow owns a standalone Weston image, guest policy, and test runner.
The image builds from the project's Git archive.
A fresh guest passed all 57 tests without a dotfiles checkout or image.
Routine Flow keeps the image local and records its deferred publication and CI decisions. [Routine Flow trial record](../openshell-routine-flow-trial.md)

## 3. Verify rollout readiness

- **Rulette.** A fresh guest checked out revision `f31cfb1` anonymously and passed one locked CLI integration test with Rust 1.99.1. [Rulette integration test](https://github.com/mkobit/rulette/blob/f31cfb12a1a8f287e03f04a96681d9124360ae33/tests/integration_test.rs)
- **OpenShell upstream.** A fresh guest checked out revision `c8053c7` anonymously and passed the documentation navigation check with Python 3.13, the version used in upstream CI. [OpenShell docs workflow](https://github.com/ai-openshell/openshell/blob/c8053c7cce54a9dc1b4996b70ddb525f22197957/.github/workflows/branch-docs.yml)

Both guests used separate policies without providers or host mounts.
Both checkouts stayed clean, and OpenShell removed the guests after the checks.
Repeat these checks in fresh guests before expanding the rollout.
Use one small change to verify host review of a guest bundle before any authorized upstream submission. [OpenShell contribution instructions](https://github.com/ai-openshell/openshell/blob/main/CONTRIBUTING.md)

## 4. Verify skills and subagents in coding tasks

Both agents ran in fresh OpenShell guests using the shared image built from `0933b388`.
Each guest fetched the public dotfiles repo anonymously and changed one sentence in the runbook.
The host fetched each result bundle into a separate review repository and verified the base commit, the exact one-line change, and `git diff --check`.

- **Codex 0.171.0.** Loaded the `technical-writing` skill from the `mkobit-dotfiles` plugin and received a review from the `engineering-code-reviewer` role.
  The REST provider accepted HTTPS after Codex fell back from WebSocket.
  [Codex provider profile](../../src/openshell/provider-profiles/codex-dispatch.json)
- **Antigravity CLI 1.5.13.** Loaded `egm-drift-report` and received a review from the EGM `egm-codebase-details` role.
  Shell commands failed when `agy` tried to open `/dev/ptmx`.
  The successful trial used native file tools for the edit and review, and the host ran the Git checks.
  The guest used a placeholder login file with a short-lived token in a temporary provider.
  [Antigravity provider profile](../../src/openshell/provider-profiles/agy-dispatch.json) · [Antigravity policy](../../src/openshell/policies/agents/agy.yaml) · [Antigravity provider and policy PR](https://github.com/mkobit/dotfiles/pull/1220)

- **Private dependency update.** A disposable guest updated one Python dependency under the repository's 14-day release age rule.
  The guest ran 385 tests and returned a lockfile diff against the reviewed base.
  The host verified the diff and signed the resulting commit on a feature branch.
  The guest used a source-only snapshot and package registry access.
  The tested repository stays on its current GitHub plan, so publication and merge stay on the host.
  [Private dependency workflow](../openshell-bootstrap.md#update-dependencies-in-a-private-repository)

## 5. Complete the remaining trials

- **Antigravity CLI.** Decide whether routine tasks need the shell tool.
  Test terminal access in a disposable guest if needed.
  Keep OAuth renewal on the host.
- **Private repository credentials.** Test read-only checkout when a fine-grained PAT is available for one repo.
  Test guest publication only in a repository where GitHub can enforce branch rules.
  Verify that a guest can sign commits directly with its dedicated signing-only key, publish to its assigned branch, and create a draft pull request.
  Confirm that the publication path refuses a different branch.
  For a task with merge permission, verify that it can merge the authorized pull request and that a changed head requires new verification. [Sidekick pilot](https://github.com/mkobit/dotfiles/pull/1240)
- **Cursor.** Verify on-demand inspection of a retained guest on WSL.
  The Windows Remote SSH trial worked when the guest downloaded the exact Cursor server archive.
  Verify the normal launch path before making it the default.
  [Cursor trial (#1177)](https://github.com/mkobit/dotfiles/pull/1177)
