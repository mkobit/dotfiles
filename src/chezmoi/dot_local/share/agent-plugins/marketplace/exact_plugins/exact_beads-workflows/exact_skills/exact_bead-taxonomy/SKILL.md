---
name: bead-taxonomy
description: >-
  Develop and enforce per-project Beads taxonomies, epic-to-leaf sizing, and main/subagent bd routing in Beads-initialized repositories.
  Use when scoping work, defining project labels, or auditing how agents use bd.
allowed-tools:
  - Bash(bd prime:*)
  - Bash(bd stats:*)
  - Bash(bd list:*)
  - Bash(bd types:*)
  - Bash(bd statuses:*)
  - Bash(bd create:*)
  - Bash(bd update:*)
  - Bash(bd dep:*)
  - Bash(bd remember:*)
---

# Beads taxonomy and scoping

Standardize how main agents and subagents classify, size, and route work through `bd`.
If Beads context is not loaded, run `bd prime`.

## Inspecting current usage

Before proposing or changing a project's taxonomy, inspect existing usage:

- Run `bd stats --json`, `bd list --json`, `bd types`, and `bd statuses` to see active types, labels, and conventions.
- Check the repository `AGENTS.md` or `.beads/` configuration for existing taxonomy rules.
- Preserve established project labels and prefixes instead of inventing parallel ones.

## Core portable vocabulary

Use a minimal cross-project label set and extend it per repo only where needed:

- `agent-ready`: Scoped, unblocked, and verifiable without human input.
- `human` / `needs-decision`: Requires human judgment, approval, or credentials.
- `discovery`: Filed via `discovered-from` during execution of another bead.
- `blocked-external`: Waiting on an outside dependency or gate (`gh:pr`, `gh:run`, timer).

## Main-agent and subagent routing

- Keep all task state, blockers, and follow-up discoveries in `bd` rather than markdown TODO lists or ad-hoc notes.
- Require the main agent to claim (`bd update --claim`) and close (`bd close`) beads; subagents report findings, changed paths, check results, and out-of-scope discoveries back to the coordinator (or file `discovered-from` beads when explicitly authorized).
- Store durable cross-compaction workflow notes with `bd remember` rather than ephemeral prose.

## Epic-to-leaf scoping

When decomposing a feature or design doc into Beads:

1. Create a parent `epic` bead for the milestone and attach a final verification or `human` gate if release approval is needed.
2. Split work into leaf beads linked with `parent-child` and `blocks` edges.
3. Size each leaf bead to fit one `bead-delegate` run: named target files or modules, explicit acceptance criteria, and a single commit or PR scope.
4. Route exploratory spikes or transient debug hypotheses into ephemeral wisps rather than permanent backlog issues.
