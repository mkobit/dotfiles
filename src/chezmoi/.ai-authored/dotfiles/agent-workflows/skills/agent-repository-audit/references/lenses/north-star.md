# Lens: `north-star`

## Target surfaces

- Explicit direction artifacts: `openspec/**`, `ROADMAP.md`, `VISION.md`, `GOALS.md`, `PRD.md`, `docs/**` architecture/strategy docs, and explicit Scope / Non-Goals sections in `README.md`.
- Cross-check surfaces: exposed features/commands/settings in code, user-facing docs, and (if read) `.beads/issues.jsonl`.

## What to flag

- **Non-goal / scope violations:** Exposed features, config options, or documented workflows contradicting explicit Non-Goals or architectural constraints in the direction artifact.
- **Stale roadmap status:** Roadmap items or `openspec/` proposals marked planned/in-progress that are already implemented in code (or advertised as shipped when unimplemented).
- **Spec-to-surface divergence:** Active `openspec/` or roadmap milestones whose exposed interfaces or constraints have drifted from the stated target architecture.

## Refusal rules

- **Fail-closed rule:** If the repository has **no** explicit direction, roadmap, vision, `openspec/`, or README scope/non-goals artifact, emit **ZERO** alignment or feature issues and at most **ONE** `human-required` item recommending creation of a direction document. Never infer or invent a product vision.
- Do **not** critique product strategy, market fit, or feature prioritization beyond what the repo's own direction artifacts explicitly state.
- Route concrete CLI flag/default mismatches to `doc-drift` and missing onboarding prose to `user-docs`.

## Execution mode boundaries

- `human-required`: Resolving scope/non-goal conflicts, deciding whether to deprecate out-of-scope features or revise the roadmap, and creating a missing direction artifact under the fail-closed rule.
