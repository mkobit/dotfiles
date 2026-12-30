# Fleet fan-out playbook

Use this playbook when auditing multiple repositories or rolling out an approved baseline upgrade across a fleet.

## 1. Define scope and batch read-only audits

1. List target repositories explicitly (for example, active public release repos vs. paused or private repos).
2. Run the [read-only audit](audit-and-propose.md#1-inspect-current-state) against every repository in scope without mutating anything.
3. Build one consolidated drift matrix:

| Repo | Visibility | `secret_scanning` | Push protection | Default token | PR approval | Rulesets | `actions.lock` | Release Please env |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `OWNER/REPO` | public | `disabled` | `disabled` | `write` | `true` | missing | present | `main`-only |

4. Group repos by plan capability and risk:
   - **Public active repos:** full baseline (secret scanning, push protection, required checks, read-only token, environment-scoped release tokens).
   - **Private repos on plans without enforced checks:** keep auto-merge off; still apply read-only default token, `actions.lock`, and package lockfiles.
   - **Paused or archived repos:** report drift but propose no routine config PRs unless risk warrants it.

## 2. Propose wave-based rollout

Before making changes, ask the user to approve:

- The exact list of repositories in each wave.
- The exact setting or PR change per repository.
- Whether to start with one canary repository before fanning out to the rest.

## 3. Execute safely

- Apply one logical change type at a time across approved repos (for example, wave 1: secret scanning + push protection; wave 2: read-only default workflow token).
- Record exact `BEFORE` and `AFTER` values for every repository in the tracking bead.
- For workflow or config changes, open one PR per repository using a feature branch and wait for required CI checks. Do not force-push or merge without approval.
- Track open secret scanning alerts or follow-up workflow verifications as separate public-safe Beads issues (no secret values, no private details).
- Re-run affected non-release workflows after permission changes before closing the tracking bead.
