# Authored plugin skills

Use `agent-workflows:write-agent-context` to write skill instructions.
Put each skill in its owning plugin under `exact_skills/exact_<skill-name>/`.
Match the frontmatter `name` to the rendered skill directory. Preserve host metadata and invocation policy unless the task changes them.
For Codex, set a quoted, nonempty `interface.display_name` in sentence case in `exact_agents/openai.yaml`.
Put supporting references in `exact_references/`. Link to them from `SKILL.md` as `references/<file>.md`.

For the base, run `mise run check:skill-content` and `mise run check:skill-metadata`.
If discovery changes, check delivery to the intended hosts and use a representative request to check skill selection.
