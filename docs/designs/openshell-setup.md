# OpenShell rollout plan

Shared OpenShell and SBX requirements, the 2026-12-20 empirical probes, boundaries, script and skill inventories, and the verification plan are now in [Sandbox isolation design](sandbox-isolation.md).
This document keeps the OpenShell-specific rollout history and remaining runtime trials.

## 1. Run repository tasks in the guest

Start one disposable guest per task from a reviewed commit in one repository.
Give the guest its project tools, writable workspace, and approved providers.
For GitHub write access, attach a Gateway provider that uses the [GitHub App](sandbox-github-app.md) to issue a short-lived installation token for that one repository.
The guest receives only a placeholder. Do not put a personal access token or the App private key in the guest.
The repository does not track a writer provider profile now (see the [OpenShell runbook](../openshell-bootstrap.md#deliver-a-public-repository-task-from-a-guest)).
Use OpenShell policies to allow the Git and GitHub API requests that the task needs.
The guest checks out the code, changes it, runs project checks, and creates a commit.

For `Verified` signatures, the preferred direction is to create the published commits through the GitHub API as the App (see [Guest signing key boundary](sandbox-isolation.md#guest-signing-key-boundary)). Do not use a host-side signing relay.
`[⚠️ UNVERIFIED]` This repository has no record of an App API commit from an OpenShell guest.
When the policy and repository rules permit publication, the guest publishes the commit and opens a pull request directly on GitHub.
Return the pull request URL and check results as the task handoff.

Enable guest merge requests for work that the repository permits the guest to merge.
Use GitHub branch rules to require signed commits, checks, and reviews as applicable.
Do not add the App to a ruleset bypass list.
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
Routine Flow keeps the image local and records its deferred publication and CI decisions in its own repository. [Routine Flow PR #393](https://github.com/mkobit/routine-flow/pull/393) · [Routine Flow run instructions](https://github.com/mkobit/routine-flow/blob/5c95f519df7e279df002c81f1d2f320178c478b8/e2e/openshell/README.md)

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

- **Antigravity CLI.** Routine AGY tasks require guest shell access (see [AGY shell boundary](sandbox-isolation.md#agy-shell-boundary)). OpenShell's `/dev/ptmx` failure blocks shell use there. Keep OAuth renewal on the host.
- **Private repository credentials.** Test read-only checkout of one private repository with a GitHub App installation token.
  Test guest publication only in a repository where GitHub can enforce branch rules.
  Verify that a guest can publish a `Verified` App commit to its assigned branch and create a draft pull request.
  Confirm that the publication path refuses a different branch.
  For a task with merge permission, verify that it can merge the authorized pull request and that a changed head requires new verification. [Sidekick pilot](https://github.com/mkobit/dotfiles/pull/1240)
- **Cursor.** Verify on-demand inspection of a retained guest on WSL.
  The Windows Remote SSH trial worked when the guest downloaded the exact Cursor server archive.
  Verify the normal launch path before making it the default.
  [Cursor trial (#1177)](https://github.com/mkobit/dotfiles/pull/1177)
