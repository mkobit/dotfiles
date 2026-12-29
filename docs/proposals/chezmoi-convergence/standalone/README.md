# Standalone dotfiles design

Design a Rust library that can resolve dotfiles rules, render files, and return a plan. Host integrations can stage the result or apply supported operations. The initial environments are Gemini Web, sandboxes, and development machines.

The design uses the [personal dotfiles proposal](https://github.com/mkobit/dotfiles/pull/1344) and [source lookup friction](https://github.com/mkobit/dotfiles/pull/1318) as reference cases. The standalone project does not import or replace an existing chezmoi deployment.

- [Decisions](decisions/README.md) records accepted behavior.
- [Questions](questions/README.md) collects unresolved choices and the cases that can settle them.
- [Paper port](paper-port/README.md) shows example rules and outcomes.
- [Execution environments](environments.md) describes the boundaries between portable work and host operations.
- [Record flow](records.md) explains how to propose, accept, and revise a choice.

The syntax is illustrative unless a decision says otherwise. No implementation is part of this design.

## Comparable designs

Nix is the reference for repeatable builds. [Flake locks](https://nix.dev/manual/nix/latest/command-ref/new-cli/nix3-flake#lock-files) pin the input graph, and [Nix builds](https://nix.dev/manual/nix/latest/command-ref/new-cli/nix3-build) produce store outputs before activation.
[NixOS](https://nixos.org/manual/nixos/stable/#sec-changing-config) activates a system configuration. [Home Manager](https://nix-community.github.io/home-manager/usage/dotfiles.html) manages files in a user's home and stops activation by default if a generated file conflicts with an existing file.
The v3 [render contract](paper-port/render-before-apply.md) also separates output from activation. It returns files and a plan that a caller can inspect without a live home directory.

[Nami](https://namios.dev/docs/nami/config-repos) is a package and configuration manager for Linux and macOS. It supports shared sets and pins remote sets by commit.
It [uses nixpkgs](https://namios.dev/docs/reference/how-it-works) and keeps generations of managed state. [NamiOS](https://namios.dev/namios/your-own) adds Linux system builds and bootable images.
Nami's shared sets give us a comparison for [base and overlay selection](journeys/base-and-overlay.md). V3 also records which rule selected each output.

Nami [links managed settings and can merge changes from apps](https://namios.dev/docs/nami/program-settings).
V3's [shared-file contract](paper-port/shared-file-edits.md) uses a supplied snapshot to show a diff and report a conflict before an edit writes.
[Nix profiles](https://nix.dev/manual/nix/latest/command-ref/new-cli/nix3-profile-rollback) and [Nami generations](https://namios.dev/docs/nami/changes#rollback) give us references for recovery of managed outputs.
Recovery for [v3 host actions](paper-port/action-graph.md) depends on what each provider can undo.
These comparisons do not change the accepted [Starlark grammar](decisions/d01.md) or [standalone scope](decisions/d02.md).

## Journeys

Each journey describes one operator goal, what the operator can see at each stage, and how they know the work is complete.
Link to paper cases for examples of the rules that support the journey.

- [Prepare a base change and apply it with an overlay](journeys/base-and-overlay.md)
