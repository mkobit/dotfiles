# Lens: `agent-ops`

## Target surfaces

- Agent instruction files: `AGENTS.md`, `CLAUDE.md`, `.agents/**`, `.claude/**`, `.cursor/**`, `.github/copilot-instructions.md`, and repo-local skills (`SKILL.md`, `references/**`).
- Ground-truth verification surfaces for static cross-checks: `package.json`, `mise.toml`, `Makefile`, `justfile`, `pyproject.toml`, `Cargo.toml`, `quality-ratchet.yaml`, `.github/workflows/**`.

## What to flag

- **Cross-format divergence:** Conflicting commands, constraints, or workflows between `AGENTS.md`, `CLAUDE.md`, `.agents/`, `.claude/`, or repo skills.
- **Stale build, test, lint, or verify commands:** Commands documented for agents that contradict repo manifests or CI jobs.
- **Broken or orphaned references:** Agent docs pointing to moved/deleted files, scripts, skills, or quality gates.
- **Surgical pruning opportunities:** Rules that change no decision, repeat harness/model defaults, duplicate another owning file, hardcode brittle environment/package lists, or over-constrain future agents with rigid step-by-step scripts where a constraint or pointer suffices.
- **Outdated AI-tool/skill conventions (`personal-agent-harness` only):** On `personal-agent-harness` / `dotfiles` repos, run targeted web searches when needed to flag deprecated tool config schemas, superseded skill frontmatter/formats, or obsolete workarounds.

## Refusal rules

- Do **not** flag the mere absence of `AGENTS.md` or `CLAUDE.md` as `P1` on simple repos with no existing agent configuration.
- Do **not** duplicate factual user-facing doc contradictions owned by `doc-drift`.

## Execution mode boundaries

- `agent-with-tooling`: Validating skill schemas or running repo-specific linters/ratchets (`required_tools`: e.g., `mise`, `npm`, repo CLI).
- `human-required`: Resolving ambiguous policy conflicts where two agent files disagree and neither is clearly canonical, or approving major convention migrations on `personal-agent-harness` repos.
