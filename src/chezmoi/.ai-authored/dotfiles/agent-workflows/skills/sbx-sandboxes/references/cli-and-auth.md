# CLI and authentication

These notes apply to Docker Sandboxes CLI (`sbx`) `0.57.0`.

## Select a command

| Need | Command |
| --- | --- |
| Discover sandboxes | `sbx ls --format json` |
| Inspect command usage | `sbx help <command>` |
| Plan configuration changes | `sbx env plan .sbx/sbxenv.yaml` |
| Create or start without attaching | `sbx env run --detach .sbx/sbxenv.yaml` |
| Run a command in a tracked environment | `sbx env exec .sbx/sbxenv.yaml -- <command>` |
| Run a command in an existing sandbox | `sbx exec <sandbox> <command>` |
| Inspect allocated host ports | `sbx ports <sandbox> --format json` |
| Inspect egress denial logs | `sbx policy log <sandbox> --json` |
| Diagnose daemon or auth failures | `sbx diagnose --format json` |

The CLI has no `sbx env ls`; use `sbx ls`.
`sbx exec` starts a stopped sandbox. `sbx env exec` requires an existing sandbox and runs no host lifecycle commands.
Detached `exec` is unsupported. Use `sbx run --detach` or `sbx env run --detach` to start a sandbox without attaching, then run commands with `sbx exec` or `sbx env exec`.

Use `--format json` or `--format yaml` for machine reads. `--format`, `--json`, and `-q` are mutually exclusive.
`sbx ls --format json` returns a direct array of objects with `snake_case` fields, not a wrapper object.
Keep stdout for results, stderr for progress and errors, and preserve each command exit code.

## Permissions and prompts

The central command policy owns SBX grants; do not add `allowed-tools` to skills.
Use `sbx help env exec` instead of `sbx env exec --help`, because approval rules match `sbx env exec`.
Request only the narrow command scope needed for the assigned environment; never grant the whole `sbx` prefix.

Confirmation requires terminal input, so piping an answer does not confirm a command.
Use `--force` or `-f` only when the operation is already authorized and the command supports it. `--no-input` fails fast instead of prompting.
`--force` does not expand task authority.
With `workspace.clone: false`, guest writes modify the host checkout directly.
`sbx kit add` can recreate a container and run startup commands; keep it outside automatic grants.
Never remove or recreate a sandbox only because a check fails.

## Authentication and restricted sessions

First check whether the active agent sandbox blocked socket, network, or state access.
Errors such as `docker login service unavailable` or a missing `/dev/kvm` can result from platform restrictions rather than a host fault.
Follow the platform escalation policy and retry before claiming expired sign-in, restarting the daemon, or deleting sockets.

If `sbx` reports an expired Docker session and starts sign-in, show the verification URL and one-time code to the user immediately.
Ask the user to run `sbx login` in an external terminal and complete browser sign-in.
Wait for the user to finish, then verify with `sbx diagnose --format json`.
SBX `0.57.0` can start the OpenAI login on the host (`sbx secret set openai --oauth`).
For Claude Code, the user stores a `claude setup-token` token as a custom secret. It does not work with the built-in `claude` agent. See [the login setup](https://github.com/mkobit/dotfiles/blob/main/docs/evals/guest-logins.md#set-up-the-claude-code-login).
Do not log in inside a guest.
Do not run `sbx diagnose --upload` without separate user approval; it sends diagnostics to Docker support.

## Teardown and pruning

Treat sandboxes as ephemeral and remove them after each task or swarm finishes to reclaim disk space.

- Remove one completed sandbox after saving needed diffs or branch changes: `sbx rm <sandbox>`.
- Confirm no sandboxes are running (`sbx ls`), then prune all stopped sandboxes: `sbx rm --all --force`.
- Local `sbx rm` deletes sandbox VM state, sandbox-added Git remotes, and sandbox-scoped secrets. It leaves host-mount directories intact, and `sbx policy log <sandbox> --json` remains readable after removal.
- Retained kit volumes survive `sbx rm` until you delete them with `sbx volume rm`.
