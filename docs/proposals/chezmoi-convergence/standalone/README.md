# Standalone dotfiles design

Design a Rust library that can resolve dotfiles rules, render files, and return a plan. Host integrations can stage the result or apply supported operations. The initial environments are Gemini Web, sandboxes, and development machines.

The design uses the [personal dotfiles proposal](https://github.com/mkobit/dotfiles/pull/1344) and [source lookup friction](https://github.com/mkobit/dotfiles/pull/1318) as reference cases. The standalone project does not import or replace an existing chezmoi deployment.

- [Decisions](decisions/README.md) records accepted behavior.
- [Questions](questions/README.md) collects unresolved choices and the cases that can settle them.
- [Paper port](paper-port/README.md) shows example rules and outcomes.
- [Execution environments](environments.md) describes the boundaries between portable work and host operations.
- [Record flow](records.md) explains how to propose, accept, and revise a choice.

The syntax is illustrative unless a decision says otherwise. No implementation is part of this design.

## Journeys

Each journey describes one operator goal, what the operator can see at each stage, and how they know the work is complete.
Link to paper cases for examples of the rules that support the journey.

- [Prepare a base change and apply it with an overlay](journeys/base-and-overlay.md)
