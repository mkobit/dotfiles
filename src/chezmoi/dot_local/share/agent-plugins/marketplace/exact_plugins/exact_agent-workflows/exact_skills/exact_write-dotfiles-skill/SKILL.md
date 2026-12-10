---
name: write-dotfiles-skill
description: Use when adding, editing, or reviewing an authored skill in the dotfiles chezmoi source.
---

# Write a dotfiles skill

## Choose a source folder

Read `src/ai/AGENTS.md` for source paths and host delivery rules.
Extend an existing skill when the same requests should load the added guidance.
Add a sibling skill when a distinct request should load its own workflow.
Put each skill in the plugin that owns its domain.

## Organize the files

Use `agent-workflows:write-agent-context` for the guidance itself.
Under the plugin, add or edit `exact_skills/exact_<skill-name>/`.
Keep the frontmatter `name` equal to the rendered folder name and use `description` to identify which requests should load the skill.
Put detail for specific cases in `exact_references/` and link to it in `SKILL.md` with the rendered path `references/<file>.md`.
Use relative links to rendered paths for other files shipped with the plugin.

For Codex-enabled skills, set a quoted, nonempty `interface.display_name` in `exact_agents/openai.yaml`.
Use sentence case in the display name.
Preserve host-specific metadata and invocation policy on edits.

## Check the result

From the repository root, run `mise run check:skill-content` and `mise run check:skill-metadata`.
See the skill content section of `src/ai/TEST.md` for scope and limits.
If paths, supporting files, or host metadata change, check the rendered skill and its references in a temporary destination.
For a new workflow or a change to skill selection, try a request that should load the skill and a similar request that should load a sibling skill or use the default workflow.
