# Delegated runs

To start a new worker, use [the one-command start](starter.md). The commands below are for a repository that has its own environment file, and for recovery.

## Launch and resume a non-interactive worker

Put `sbx env exec` flags before the environment path, pass dynamic values as positional arguments to `sh -c` so prompts and session IDs are never shell-evaluated, close stdin (`</dev/null`), capture stdout and stderr to a host log, and preserve the worker exit code.

```sh
sbx env exec --name "$SBX_SANDBOX_NAME" "$SBX_ENVIRONMENT" -- sh -c \
  'cd "$2" && exec "$1" exec --model "$3" --disable hooks --dangerously-bypass-approvals-and-sandbox "$4" </dev/null' \
  sbx-codex "$CODEX_EXECUTABLE" "$SBX_GUEST_WORKDIR" "$CODEX_MODEL" "$SBX_TASK_PROMPT" \
  >"$SBX_TASK_LOG" 2>&1
```

To resume an interrupted session, pass `exec resume` with the recorded session ID (`"$5" "$4"`), use a new host log path so prior evidence stays intact, and keep the recorded sandbox name and model unless a change is authorized.

`--disable hooks` and `--dangerously-bypass-approvals-and-sandbox` apply only to the inner guest process; never use them on a host process.
Keep a durable host record with the effective sandbox name, environment path, clone or worktree, branch, model, session ID, and log paths.

## Recovery ownership gate

Silence or a disconnect does not prove that a writer stopped.
Before resuming or replacing a worker:

1. Confirm the previous writer and writable child processes have stopped.
2. Preserve the sandbox, uncommitted changes, session, and prior logs.
3. Reconcile branch, PR, and check state before repeating any external side effect.

A nonzero exit is evidence, not permission to discard changes or start a duplicate writer.
Stop on authentication, quota, or unavailable-model errors and report the required action.

## GitHub App token brokerage

Keep `~/.config/github-apps/*.pem` and all human signing keys outside every worker guest.
Bind a short-lived, single-repository installation token through SBX's secret command broker so the guest sees only a proxy placeholder (`GH_TOKEN`):

```sh
sbx secret set github --sandbox "$SBX_SANDBOX_NAME" \
  --command "github-app-mint-token --repo $REPO_SLUG --profile author" \
  --refresh 55m
```

Use `--profile read` for read-only tasks and `--profile author` for authorized branch and PR tasks.
State in the prompt if the worker may merge; see [the prompt rules](starter.md#write-the-prompt).
Never omit `--repo` (or `--repo-id`); single-repository scoping is the primary per-repo guard because SBX network egress rules are domain-only.
After teardown, remove both the sandbox and its scoped secret (`sbx rm --force "$SBX_SANDBOX_NAME"` and `sbx secret rm github --sandbox "$SBX_SANDBOX_NAME" -f`).
`sbx policy log "$SBX_SANDBOX_NAME" --json` persists after removal for egress audit.
See [GitHub App token brokerage](https://github.com/mkobit/dotfiles/blob/main/docs/designs/sandbox-github-app.md) for key custody, Verified API commits, and merge separation.
