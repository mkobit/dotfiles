# Routine Flow OpenShell trial

## Plan

1. Run the current Routine Flow smoke test in a fresh guest with the existing project trial image and locked dependencies.
2. Check that Obsidian and its Chromium processes exit after a passing test and a deliberate setup failure.
3. Run the full headless suite in a fresh guest if both cleanup checks pass.
4. Record the result and any decisions that need the maintainer. Review guest or project changes before wider use.

Use a disposable guest without providers or host mounts.
Keep the live Gateway configuration, SBX, and the chezmoi-skills pilot unchanged.

## Evidence

- Routine Flow base revision `cc5afb38359c10789be4d8920448c011dbc1cd7e`.
- Project trial image `dotfiles-openshell-routine-flow:trial-54bc045b`.
- The guest installed Bun 1.4.4, Beads 1.3.1, and the locked project dependencies.
- The previous trial passed one test after a disposable CDP shutdown change. [Trial #1177](https://github.com/mkobit/dotfiles/pull/1177)

## Decisions for the maintainer

Record decisions here if the trial needs a change outside Routine Flow or a change to the live Gateway.
