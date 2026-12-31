# Lens: `doc-drift`

## Target surfaces

- User-facing docs: `README.md`, `docs/**`, `CHANGELOG.md` (unreleased/latest claims), public entry-point doc comments.
- Ground truth: CLI parsers, public exports, settings/config schemas, default-value definitions, manifests (`package.json`, `manifest.json`, `pyproject.toml`, `Cargo.toml`, `mise.toml`), and `.github/workflows/**`.

## What to flag

Flag only **factual incorrectness** where user-facing documentation contradicts the repository at `commit_sha`:

- **Mismatched interfaces or defaults:** Documented CLI flags, subcommands, settings keys, UI commands, default values, or enum options that contradict code or schemas.
- **Outdated version / runtime floors:** Documented Node/Python/Obsidian/OS requirements contradicting manifests (`engines`, `minAppVersion`, `requires-python`, `mise.toml`) or CI matrices.
- **Broken internal references or stale snippets:** Markdown links to moved/deleted repo files or anchors, or code examples invoking removed symbols/import paths.

## Refusal rules

- **Incompleteness is NOT drift:** Explicitly refuse to flag natural high-level incompleteness (e.g., README omitting internal helpers or minor flags). Route missing user onboarding sections to `user-docs`.
- Route broken image/video links to `visual-media`, and pure agent-config defects (`AGENTS.md`, `CLAUDE.md`, `.agents/`, `.claude/`) to `agent-ops`.

## Execution mode boundaries

- `human-required`: Contradictions where code and docs/specs disagree and static evidence cannot determine whether code has a regression or documentation is outdated.
