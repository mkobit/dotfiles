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
- Project trial image `dotfiles-openshell-routine-flow:trial-54bc045b`, local image ID `sha256:b0ad92f7a77c0f2f74f755f20232c1849f878722672889237f4e9c1c0b1a4cd6`.
  The guest installed Bun 1.4.4, Beads 1.3.1, and the locked project dependencies.
  It used Obsidian 1.15.1.
- The stock guest smoke test failed before Obsidian accepted a debug connection.
  Xvfb reported that it could not compile its keyboard map.
  The trial reused the earlier guest-only Xvfb shim for identity calls that request the process's current unprivileged ID.
  The guest kept writable test files under `/var/tmp` and used the previous guest policy with writable `/dev/shm`. [Prior trial](https://github.com/mkobit/dotfiles/pull/1177)
- The smoke test and the deliberate setup-failure test passed with graceful CDP shutdown.
  Process and directory checks found no live Obsidian or Chromium processes and no remaining fixture directories after either test.
  The final patch passed both tests in a separate container, where the process-termination unit tests, type check, and targeted lint also passed. [Routine Flow PR #386](https://github.com/mkobit/routine-flow/pull/386)
- A second fresh guest passed all 57 tests in five minutes with `bun run test:e2e:headless`.
  No live Obsidian or Chromium processes or fixture directories remained after the run.
  Both trial guests were removed.
- Routine Flow merged the teardown fix as `16aa228` after all seven PR checks passed. [Routine Flow PR #386](https://github.com/mkobit/routine-flow/pull/386)

## Decisions for the maintainer

Decide whether Routine Flow should own a maintained OpenShell project image before making this trial a routine check.
The trial used a local image tag and an Xvfb diagnostic shim.
Choose a supported Xvfb setup under the existing guest restrictions before publishing or reusing the image.

## Next trial

Use a disposable guest and the same policy as this trial.
Test whether an Xvfb build with an integrated keyboard compiler can start under that policy without the temporary shim.
Review its source and pin its version before building the candidate project image. [Integrated compiler example](https://github.com/unpins/xvfb#build-notes)

1. Run `xvfb-run -a xdpyinfo` to verify that the X server accepts a client connection.
2. Run the Routine Flow smoke and deliberate setup-failure specs, then run `bun run test:e2e:headless` in a fresh guest.
3. Check for live Obsidian and Chromium processes and remaining fixture directories after each run.
