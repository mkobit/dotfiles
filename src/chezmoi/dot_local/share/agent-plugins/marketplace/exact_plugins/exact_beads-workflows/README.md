# Beads workflows plugin

Modular workflow skills for teams using Beads (`bd`).
This file is source documentation only and is excluded from deployment by `ai/plugin-ignore`.
Skills here depend unidirectionally on `agent-workflows` for general delegation, handoff, and sandbox orchestration; `agent-workflows` remains Beads-agnostic.

## Skills

- `exact_skills/exact_bead-delegate/` — End-to-end delegated execution of a single bead in an isolated worktree.

## Adding new skills

Add each new skill as a sibling folder under `exact_skills/exact_<skill-name>/` with:

- `SKILL.md` (required) — Tight, declarative workflow instructions that do not duplicate `bd prime`.
- `exact_agents/openai.yaml` (optional) — Codex display metadata.
- `exact_references/` (optional) — On-demand reference files if a skill grows beyond concise `SKILL.md` limits.

Planned extension areas:

- Taxonomy and labeling policy.
- Wisp and molecule runners.
- Batch triage.
