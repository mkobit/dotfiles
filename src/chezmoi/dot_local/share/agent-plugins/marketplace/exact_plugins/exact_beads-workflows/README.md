# Beads workflows plugin

Modular workflow skills for teams using Beads (`bd`).
This file is source documentation only and is excluded from deployment by `ai/plugin-ignore`.
Skills here depend unidirectionally on `agent-workflows` for general delegation, handoff, and sandbox orchestration; `agent-workflows` remains Beads-agnostic.

## Skills

- `exact_skills/exact_bead-delegate/` — End-to-end delegated execution of a single bead in an isolated worktree.
- `exact_skills/exact_bead-taxonomy/` — Per-project taxonomy development, epic-to-leaf sizing, and main/subagent `bd` routing.
- `exact_skills/exact_bead-hitl/` — Mobile-first async human-in-the-loop gate and decision batching.
- `exact_skills/exact_bead-autopilot/` — Multi-bead autonomous drain loop with stop conditions and `bd merge-slot` coordination.
- `exact_skills/exact_bead-triage/` — Backlog hygiene, `discovered-from` promotion, and formula/wisp routing.
- `exact_skills/exact_beads/` — CLI reference for managing Beads issues, dependencies, and local issue history with `bd`.

## Adding new skills

Add each new skill as a sibling folder under `exact_skills/exact_<skill-name>/` with:

- `SKILL.md` (required) — Tight, declarative workflow instructions that do not duplicate `bd prime`.
- `exact_agents/openai.yaml` — Set `interface.display_name` for skills enabled in Codex.
- `exact_references/` (optional) — On-demand reference files if a skill grows beyond concise `SKILL.md` limits.
