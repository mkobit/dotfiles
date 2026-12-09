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

## Xvfb follow-up

The follow-up used Routine Flow revision `16aa228` with the same guest policy and no diagnostic shim.
It tested the Linux x86-64 release of `unpins/xvfb` at tag `v21.1.24-1` and verified the download checksum.
An X11 client connected with the correct Xauthority cookie in a disposable container, and the server rejected a client without the cookie. [Pinned Xvfb release](https://github.com/unpins/xvfb/releases/tag/v21.1.24-1)

In the OpenShell guest, the same Xvfb binary failed to compile its keyboard map and the X11 client could not connect.
The Linux keyboard compiler calls `memfd_create`, which returned `EPERM` in a direct guest probe.
The trial stopped before the Playwright tests. [Keyboard compiler source](https://github.com/unpins/xvfb/blob/a6233f99a1d089597aff3913b0aec4108719debd/patch-ddxload.py#L47-L65)

## Weston follow-up

The disposable project image added Debian Bookworm Weston `10.0.1-1+b1` and `wayland-utils` `1.1.0-1+b1`.
The default desktop shell stopped when it could not launch its helper processes because `seteuid` failed.
The kiosk shell started in the same guest, and `wayland-info` connected. [Weston manual](https://manpages.debian.org/bookworm/weston/weston.1.en.html)

Set `XDG_RUNTIME_DIR` to a private directory with mode `0700` under `/var/tmp`.
Set `WAYLAND_DISPLAY=wayland-routine-flow` and `XDG_SESSION_TYPE=wayland` for the client and clear `DISPLAY`.
Start the compositor with this command.

```sh
weston --no-config --shell=kiosk-shell.so --backend=headless-backend.so \
  --use-pixman --width=2560 --height=1440 --socket=wayland-routine-flow
```

The smoke test and deliberate setup-failure test passed with `bun run test:e2e` over that socket.
A second fresh guest passed all 57 tests in six minutes with `bun run test:e2e --workers=1`.
No live Obsidian or Chromium processes or fixture directories remained after any test run.
The compositor stopped and the trial guests were removed.

## Standalone project image

Routine Flow owns the image, guest policy, and test runner.
The image builds from a Routine Flow Git archive using digest-pinned Debian and Bun images.
A fresh OpenShell guest passed all 57 tests in 4.5 minutes without a dotfiles checkout or image.
The runner removed its scratch directory, and OpenShell removed the guest. [Routine Flow PR #393](https://github.com/mkobit/routine-flow/pull/393)

The project records the remaining decisions about Obsidian checksum verification, Debian package snapshots, publication, and image CI in its run instructions. [Routine Flow run instructions](https://github.com/mkobit/routine-flow/blob/5c95f519df7e279df002c81f1d2f320178c478b8/e2e/openshell/README.md)
