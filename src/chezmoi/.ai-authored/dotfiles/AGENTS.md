# Authored plugin skills

Use `agent-workflows:write-agent-context` to write skill instructions.
Put each skill in its owning plugin under `skills/<skill-name>/`.
Match the frontmatter `name` to the rendered skill directory. Preserve host metadata and invocation policy unless the task changes them.
Use normal file names. chezmoi does not deploy this folder, so its `dot_`, `exact_`, and `executable_` prefixes have no effect.
Put supporting references in `references/`. Link to them from `SKILL.md` as `references/<file>.md`.

For the base, run `mise run check:skill-content`.
If discovery changes, check delivery to the intended hosts and use a representative request to check skill selection.
