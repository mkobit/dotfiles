# Dependency update and auto-merge policy

* **Status:** Policy accepted. Auto-merge is off until the [preconditions](#preconditions) are complete.
* **Decision date:** 2026-12-25. This replaces the 2026-12-24 decision that a person merges every update PR.
* **Tracking:** Beads `dotfiles-264`

## Policy

* Each dependency has one updater.
  Dependabot updates GitHub Actions together with `actions.lock`.
  Renovate updates binaries, mise tools, AI plugins, and uv dependencies.
  Until each dependency moves to Renovate, its current updater keeps it.
* Updates run weekly with a 21-day release cooldown.
  These tools have a different cooldown, by owner decision:

  | Tool | Cooldown | Run |
  | :--- | :--- | :--- |
  | `sbx`, `openshell` | 2 days | Daily |
  | `agy`, `claude`, `codex` | 5 days | Weekly |
  | `mise` | 14 days | Weekly |
  | `bkt` | 60 days | Weekly |
* Auto-merge is denied by default.
  Only the updates in the [allow list](#allow-list) can use it, and only with the 21-day cooldown and all required checks.
* A repository that cannot enforce required checks does not use auto-merge.
  This includes private repositories on the current GitHub plan.
* AI plugins and agent skills never use auto-merge, because of their supply chain risk.
  Their cooldown is at least 21 days.
* Other repositories set their own allow list.
  They start with no auto-merge.

## Allow list

### Development dependencies: patch and minor

`ruff`, `ty`, `pytest`, and `pytest-*`.
Required CI runs them, and no deployed tool uses them.
A minor update of a `0.x` version is manual, so `ruff` and `ty` get only patch updates now.

A PR can use auto-merge only if each package that it changes in `uv.lock` is used only by development dependencies.
For example, `pytest` shares `packaging` and `pygments` with deployed tools.
An update that also changes one of them is manual.

### Command-line binaries: patch only

| Binary | Use |
| :--- | :--- |
| `bat` | Shows files |
| `btop` | Shows system load |
| `eza` | Lists files |
| `fd` | Finds files |
| `jq` | Reads JSON |
| `ripgrep` | Searches text |
| `shellcheck` | Checks shell scripts in CI |
| `watchexec` | Runs a command when files change |

These tools run only on request.
They hold no credentials.

## Always manual

All major updates and all `0.x` minor updates are manual.
A binary that is not in the allow list is manual.

| Dependency | Reason |
| :--- | :--- |
| `fzf`, `starship`, `zoxide`, `zellij` | The shell evaluates their output at startup |
| `gh`, `gh-stack` | They use GitHub credentials |
| `gh-actions-lock` | It writes the lock that protects GitHub Actions |
| `betterleaks` | It is a security control |
| `delta` | Git starts it for each diff |
| `nvim` | It loads plugins and is the default editor |
| `bkt` | It stores command output, and has a 60-day cooldown |
| `hadolint` | CI does not run it |
| `chafa` | Its catalog has no Renovate annotation |
| `claude`, `codex`, `agy`, `pi` | Agents can read credentials and change code |
| `sbx`, `openshell` | They are the sandbox boundary |
| `mise`, `uv`, `chezmoi` | They install other software |
| mise global tools | They are runtimes or services |
| AI plugins | Their text instructs agents, so a person must read it |
| Docker images, GitHub Actions, Renovate config | They control CI or guests |
| Other Python dependencies | Deployed tools use them |

## Required checks on `main`

* `Lint and type check`
* `skill-filter-compat`
* `integration (ubuntu-24.04)`
* `integration (ubuntu-24.04-arm)`
* `Validate catalog updates`

`Validate catalog updates` stops a merge when a PR changes a version without its checksums.
On updater branches (`renovate/` and `automation/`), it also stops a merge when a PR changes other catalog fields.
Auto-merge can apply only to updater branches.
The ruleset has no bypass actor.

These criteria from the earlier design are not necessary:

* **Branches must be up to date.**
  Checks run on GitHub's test merge, and each update changes only its own pins.
* **`verify` for `actions.lock`.**
  The Renovate App has no `workflows` permission, so it cannot change the lock or a workflow.
* **OpenShell image check.**
  Docker images are manual.

## Controls on the updater

An updater must not be able to weaken the checks that permit its merge.

* The Renovate App has no `workflows` permission and no ruleset bypass.
* The live run takes its global configuration from trusted `main`.
  Its `force` block has priority over [renovate.json](../../.github/renovate.json).
  It permits no post-upgrade commands.
* [Separate jobs](../../src/renovate/README.md#catalog-checksums) calculate checksums and write them.
  The write token stays away from downloaded files.
* `Validate catalog updates` runs its validator from trusted `main`, not from the PR.
* The App can still write files that other required checks use, such as `.github/scripts/` and `.github/actions/`.
  The [scope check](#preconditions) must close this gap before auto-merge starts.

## Accepted risks

* A bad release can reach the host at the next `chezmoi apply` without a human review.
  The cooldown gives upstream users time to find it, but does not prove that it is safe.
* macOS integration is not a required check, and CI does not run Intel macOS binaries.
  Their checksums come from the downloaded files only.

## Preconditions

1. Renovate owns the allowed dependencies and has opened correct PRs for them.
2. Allowed updates have their own Renovate groups and branch prefix.
   One group must not mix allowed and manual packages, or patch and minor updates of binaries.
3. A scope check runs from trusted `main` as part of a required check.
   For the auto-merge branch prefix, it fails on a file, package, or update type that is not in the allow list.
   It also fails when `uv.lock` changes a package that a deployed tool uses, or a release that is less than 21 days old.
4. Required Linux CI runs each allowed binary, for example with `--version`.
   Most current tests check only that the binary is on `PATH`.
5. Tests show that these PRs cannot merge: missing checksums, an extra file, a manual package, and a failed binary.

## Rollout

1. Complete the preconditions with auto-merge off.
2. Enable auto-merge for the binaries, and watch one PR from creation to merge.
   Confirm that the `main` ruleset accepts a PR from the App without an extra approval.
3. Enable it for the development dependencies.
4. To stop, set `automerge` and `platformAutomerge` to `false` in [config-live.json](../../src/renovate/config-live.json), and disable auto-merge on open PRs.

## Sources

* [Renovate automerge](https://docs.renovatebot.com/key-concepts/automerge/)
* [Renovate minimum release age](https://docs.renovatebot.com/key-concepts/minimum-release-age/)
* [GitHub required status checks](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets#require-status-checks-to-pass-before-merging)
