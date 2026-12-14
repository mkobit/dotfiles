# Research and agent skills

This topic covers the path from a request in chat to a skill that an agent can use.
The operator should be able to return later and recover what the agent learned, which source it used, and why it proposed a change.

## Evidence and case

The [AI deployment guide](../../../../src/ai/README.md) distinguishes complete upstream packages, selected upstream skills, and authored plugins.
A complete package can include hooks and agents as well as skills. This affects whether an upstream pin or a local edit is the right place for an adaptation.
The [EGM catalog update](https://github.com/mkobit/dotfiles/commit/3aaea412fbbf85cad18d54262f74a79c234b092c) is an example of a version, commit, and archive hash that changed together.

Use one such update as a review case. Can a later chat use the research note and source diff to explain the choice and identify what still needs verification?
The [AI checks](../../../../src/ai/TEST.md) can provide evidence about rendered files.
A host registration and a skill loaded in a new session are separate results.

## Open questions

- What must a research note retain so a later agent can resume a decision without the original chat?
- When should the base take a complete package, select individual skills, or adapt an idea in a local plugin?
- What can a preview prove about one skill on two hosts, and what needs a live session?
