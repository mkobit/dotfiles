# Start a sandbox for a task

One command creates the sandbox and starts Codex with the task:

```sh
sbx env run ~/.local/share/sbx-launch/codex.yaml --name "$task" --env-arg repo="$repo" -- "$prompt"
```

Set `task` to a short sandbox name, `repo` to `owner/name`, and `prompt` to the goal, the checks, and the pull request rule.
Run it, or give it to the user with the values filled in. Do not add setup commands: the guest does the setup.

The guest clones the repository, gets the Beads database if the repository has one, installs the mise tools, and runs Codex.
When Codex exits, the guest releases the Beads claims that the worker still holds.
It mounts no host files, so work that is not pushed is lost when you remove the sandbox.
SBX shows a plan and asks for approval, because the token command runs on the host. Without a terminal, review `sbx env plan` with the same arguments, then add `--force`.

| `--env-arg` | Default | Use |
| --- | --- | --- |
| `repo` | `mkobit/dotfiles` | Repository to clone. The token is for this repository only |
| `access` | `author` | `author` can push and open pull requests. Use `read` for a task that changes nothing |
| `model`, `effort` | See the file | Codex model and reasoning effort |

Run the same command with the same name and a new prompt to give more work to the same guest.
For an interactive Codex session, omit `-- "$prompt"`. This works for a new guest or an existing one, and needs a terminal, so give the command to the user.
Claude Code has no supported membership login in SBX. Use an OpenShell guest for it.

## Write the prompt

State if the worker may merge. The default text is: "Open a pull request. Do not merge, and do not enable auto-merge."
Permit a merge only when the user says so, and only in a repository that has required checks: "You may merge this pull request with `gh pr merge --auto --squash`."
Without required checks, `gh pr merge --auto` merges immediately, before CI finishes.
GitHub uses the same write permission for a push and a merge, so the token does not enforce this difference. Only the repository rules can.

If the repository has a `.beads` directory, state if the worker may change Beads.
Its actor is `codex-sbx-NAME`. If it may, tell it to close or unclaim its issue and to run `bd dolt push` at the end.
The `read` profile cannot push Beads.

## Look at the work

The command prints the worker's output. The guest keeps the full conversation:

```sh
sbx exec "$task" sh -c 'cat ~/.codex/sessions/*/*/*/*.jsonl'
```

## Add a kit

The file uses the kits `personal-base`, `agent-codex`, `beads`, and `python` from `~/.local/share/sbx-kits`.
`dolt`, `chromium-headless`, and `xvfb-electron` are also there.
SBX merges a second file after the first and joins the `kits` lists, so put a task's extra kits in a second file and pass both paths.
If a task needs something that no kit has, make a new small kit. Do not add it to `personal-base`.

A repository can also have its own `.sbx/sbxenv.yaml` with a project kit. See [environments and kits](environments-and-kits.md).

## Remove

This removes the sandbox and its token:

```sh
sbx env rm --force ~/.local/share/sbx-launch/codex.yaml --name "$task"
```
