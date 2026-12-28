# Start a sandbox for tasks

Use one sandbox with agents inside it unless the user asks for more.
Run these commands on the host, or give them to the user with the values filled in.
There is no launch wrapper.

Get the repository's own facts first, from its `AGENTS.md`, its `.sbx/` directory or the overlay: kit, checks, task tracker, and whether the task needs write access.

In the commands, set `repo` to `owner/name` and `task` to a short sandbox name.

## Select the layers

Start from an agent and add only the kits that the task needs.
To change the agent, change the agent name and its `agent-` kit. The other kits stay the same.

| Kit in `~/.local/share/sbx-kits` | Adds |
| --- | --- |
| `personal-base` | `mise`, `chezmoi`, base command-line tools, and GitHub access |
| `agent-codex` | Codex settings that stop usage events, which the network policy blocks |
| `beads` | `bd`, and HTTPS access to a Beads remote that has an SSH URL. Only for a repository that has a `.beads` directory |
| `dolt` | `dolt` |
| `python` | Access to PyPI |
| `chromium-headless`, `xvfb-electron` | Browser and desktop app tests |

If a task needs something that no kit has, make a new small kit. Do not add it to `personal-base`.
Claude Code has no supported membership login in SBX, so there is no `agent-claude` kit. Use an OpenShell guest.

## Create, then clone in the guest

Mount an empty directory and clone in the guest, so that the guest cannot read host files.

```sh
dir="$HOME/.cache/sbx-work/$task"; kits="$HOME/.local/share/sbx-kits"
mkdir -p "$dir"
sbx create codex "$dir" --name "$task" --kit "$kits/personal-base" --kit "$kits/agent-codex"
```

Add `--kit "$kits/python"` when the project needs it.
If the repository has a `.beads` directory, also read [Beads in a guest](#beads-in-a-guest).
[Give GitHub access](#give-github-access) before you clone a private repository.

```sh
sbx exec "$task" git clone "https://github.com/$repo.git" /home/agent/repo
```

### Use a tracked environment

A repository `.sbx/sbxenv.yaml` with `clone: true` needs a host clone.
Use it when the task needs the project kit, and mount a fresh clone, not the user's checkout.
A guest can read every file in the mounted directory at `/run/sandbox/source`, including untracked files such as `.env`.

```sh
git clone "https://github.com/$repo.git" "$HOME/.cache/sbx-work/$task"
cd "$HOME/.cache/sbx-work/$task"
sbx env create .sbx/sbxenv.yaml --name "$task"
```

For commits that are not on GitHub, clone the local repository with `git clone --no-local`.
SBX asks for approval the first time that it mounts the clone.

## Give GitHub access

Select the profile and the prompt text for the task:

| Task | Profile | Put this in the prompt |
| --- | --- | --- |
| Read only | `read` | Nothing |
| Open a pull request | `author` | Do not merge, and do not enable auto-merge. |
| Open and merge a pull request | `author` | You may merge this pull request with `gh pr merge --auto --squash`. |

`read` is the default.
Permit a merge only when the user says so, and only in a repository that has required checks.
Without required checks, `gh pr merge --auto` merges immediately, before CI finishes.
GitHub uses the same write permission for a push and a merge, so the `author` token does not enforce this difference.
Only the repository rules can: if an author must not be able to merge, require an approving review from a different identity.

```sh
sbx secret set github --sandbox "$task" --command "$(command -v github-app-mint-token) --repo $repo --profile read"
```

## Start the agent

For an interactive session in the guest clone:

```sh
sbx run --name "$task" -w /home/agent/repo
```

For one task without prompts, put the goal, the checks, and the pull request rule in the prompt:

```sh
sbx run --name "$task" -w /home/agent/repo -- exec --dangerously-bypass-approvals-and-sandbox "$prompt"
```

The guest is the boundary, so the bypass option applies only in the guest.
Omit `-w` for a tracked environment. For a worker that another agent starts, use [delegated runs](delegated-runs.md).
Join the commands with `&&` when the user wants one line to paste.

## Beads in a guest

Skip this section when the repository has no `.beads` directory.

Give each worker its own actor, so that its issues, comments, and claims show who made them.
Add these options to `sbx create`; the name is `AGENT-RUNTIME-TASK`:

```sh
--kit "$kits/beads" --env BEADS_ACTOR="codex-sbx-$task"
```

After the clone, get the issue database:

```sh
sbx exec -w /home/agent/repo "$task" sh -c 'chmod 700 .beads && bd bootstrap --yes'
```

State in the prompt if the worker may change Beads.
If it may, use the `author` profile, and tell the worker to close or unclaim its issue and to run `bd dolt push` at the end.
The `read` profile cannot push Beads.

After each run, also after a run that failed, release the claims that the worker still holds.
This does nothing when there are none:

```sh
sbx exec -w /home/agent/repo "$task" sh -c 'ids=$(bd list --assignee "$BEADS_ACTOR" --status in_progress --limit 0 --json | jq -r ".[].id"); [ -z "$ids" ] || { bd unclaim $ids && bd dolt pull && bd dolt push; }'
```

## Remove

Push the guest commits that you need first, because removal deletes the guest clone.
With a tracked environment, `git fetch "sandbox-$task"` in the host clone also saves them.

```sh
sbx rm --force "$task"
```

Check `sbx secret ls` for a token that remains.
Delete the directory only after you have the commits you need.
