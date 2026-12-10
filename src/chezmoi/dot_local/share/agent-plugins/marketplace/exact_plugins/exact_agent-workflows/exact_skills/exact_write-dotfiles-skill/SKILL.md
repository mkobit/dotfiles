---
name: write-dotfiles-skill
description: Add, edit, or review a skill authored in the dotfiles chezmoi source.
---

# Write a dotfiles skill

Read `src/ai/AGENTS.md` for deployment, or `src/base/src/ai/AGENTS.md` in an overlay checkout.
Use `agent-workflows:write-agent-context` for content.
Add a skill to its owning plugin under `exact_skills/exact_<skill-name>/`.
Reuse an existing skill when the same request should load it.

Match frontmatter `name` to the rendered folder name and preserve host metadata and invocation policy.
For Codex, set a quoted, nonempty `interface.display_name` in sentence case in `exact_agents/openai.yaml`.
Put rare details in `exact_references/`. Link to them from `SKILL.md` as `references/<file>.md`, without the source prefix.

Use `mise run check:skill-content` and `mise run check:skill-metadata` for the base. See `src/ai/TEST.md` for overlay validation.
If discovery changes, verify that the intended hosts receive the skill and that a similar request still selects the correct workflow.
