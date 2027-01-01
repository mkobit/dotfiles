# Start a sandbox for a task

Run this from the root of the repository:

```sh
sbx env run --name "$task" -- "$prompt"
```

Set `task` to a short sandbox name, and `prompt` to the goal, the checks, and the pull request rule.
For Claude Code, add `--env-arg agent=claude`. For Antigravity CLI, add `--env-arg agent=agy`. The default agent is Codex.
Use a separate name for `agy`. A sandbox of Codex or Claude Code does not contain it.
SBX merges `~/.sbxenv.yaml` (the agents, the shared kits, and the GitHub token) with the `sbxenv.yaml` in the current directory.
If the repository has no `sbxenv.yaml`, add `--env-arg repo=owner/name`, or [add the file](#add-the-file-to-a-repository).
Run it, or give it to the user with the values filled in. Do not add setup commands: the guest does the setup.

The guest clones the repository, gets the Beads database if the repository has one, installs the mise tools, and runs the agent.
When the agent exits, the guest releases the Beads claims that the worker still holds.
It mounts no host files, so work that is not pushed is lost when you remove the sandbox.
SBX shows a plan and asks for approval, because the token command runs on the host. Without a terminal, review `sbx env plan` with the same arguments, then add `--force`.

| `--env-arg` | Default | Use |
| --- | --- | --- |
| `agent` | `codex` | `codex`, `claude`, or `agy` |
| `repo` | From the repository file | Repository to clone. The token is for this repository only |
| `access` | `author` | `author` can push and open pull requests. Use `read` for a task that changes nothing |
| `model`, `effort` | See the file | Model and reasoning effort. For `agy`, the model name includes the effort (`agy models`) |

Run the same command with the same name and a new prompt to give more work to the same guest.
For an interactive session, omit `-- "$prompt"`. It needs a terminal, so give the command to the user.
The guest clones from GitHub, so it does not have commits or files that are only on the host.
If Claude Code says that it is not logged in, see [the login setup](https://github.com/mkobit/dotfiles/blob/main/docs/evals/guest-logins.md#set-up-the-claude-code-login).

## Write the prompt

State if the worker may merge. The default text is: "Open a pull request. Do not merge, and do not enable auto-merge."
Permit a merge only when the user says so, and only in a repository that has required checks: "You may merge this pull request with `gh pr merge --auto --squash`."
Without required checks, `gh pr merge --auto` merges immediately, before CI finishes.
GitHub uses the same write permission for a push and a merge, so the token does not enforce this difference. Only the repository rules can.

If the repository has a `.beads` directory, state if the worker may change Beads.
Its actor is `AGENT-sbx-NAME`. If it may, tell it to close or unclaim its issue and to run `bd dolt push` at the end.
The `read` profile cannot push Beads.

## Look at the work

The command prints the worker's output. The guest keeps the full conversation:

```sh
sbx exec "$task" sh -c 'cat ~/.codex/sessions/*/*/*/*.jsonl'    # Codex
sbx exec "$task" sh -c 'cat ~/.claude/projects/*/*.jsonl'       # Claude Code
```

## Add the file to a repository

Put this in `sbxenv.yaml` in the repository root. Do not put secrets or host commands in it:

```yaml
schemaVersion: "1"
args:
  repo:
    required: false
    default: owner/name
```

A repository file can run commands on the host, so read the plan before you approve it in a repository that you do not control.

## Add a kit

`~/.sbxenv.yaml` uses the kits `personal-base`, `agent-codex`, `agent-claude`, `beads`, and `python` from `~/.local/share/sbx-kits`. `agent=agy` adds `agent-agy`.
`dolt`, `chromium-headless`, and `xvfb-electron` are also there.
SBX joins the `kits` lists of the two files, so list a project's extra kits in its `sbxenv.yaml`.
If a task needs something that no kit has, make a new small kit. Do not add it to `personal-base`.

A project kit can be a directory in the repository, such as `./kit`. See [environments and kits](environments-and-kits.md).

## Remove

This removes the sandbox and its token:

```sh
sbx env rm --force --name "$task"
```
