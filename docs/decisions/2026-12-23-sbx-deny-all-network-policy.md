# Deny all SBX network access by default

## Context

The SBX `balanced` preset let every sandbox reach 192 host patterns, including `**.amazonaws.com` and `**.googleapis.com`.
Most tasks need only a model API, GitHub, and package registries.

## Decision

Set the global policy to `deny-all`. Each kit declares the hosts that it needs.
`run_after_04_setup-network-policy.py.tmpl` removes each global network rule that `ai.agents.sandboxes.sbx.policy.global_allow` does not declare.
The list is empty here. An overlay can add hosts.

The script does not use `sbx policy reset`, because a reset restarts the daemon and stops all sandboxes.
It uses `--force`, because SBX asks for confirmation on each removal.
It does not change rules that have a sandbox scope.

## Evidence

Probes on SBX `0.57.0`, 2026-12-23:

- [Docker's local policy documentation](https://docs.docker.com/ai/sandboxes/security/policy/) states that kit rules apply under `deny-all`, and that a deny rule from any source overrides an allow rule.
- `codex`, `claude`, and `shell` sandboxes installed `.sbx/kit`. `shell` also installed `personal-base`.
- GitHub and PyPI were reachable from `codex` and `claude`. `example.com` and `gitlab.com` returned HTTP 403.
- `shell` failed before the kits declared `dhi.io`, because the base image uses that `apt` repository.

## Consequences

- A repository without a kit must use `personal-base`, or its guest cannot reach GitHub from `claude`.
- `chezmoi apply` removes a host that you approved for all sandboxes. Add the host to a kit to keep it.
- The kit builder sandbox can still reach all hosts, because its own kit declares `**`.

## Rollback

Revert the script and apply first, or the next apply removes the rules again.
Then restore the preset. These commands are not tested here. The reset stops all sandboxes and deletes all custom rules:

```sh
sbx --no-input policy reset --force
sbx policy init balanced
```
