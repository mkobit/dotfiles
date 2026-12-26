# Start a sandbox for tasks

Use one sandbox with agents inside it unless the user asks for more.
Run these commands on the host, or give them to the user with the values filled in.
There is no launch wrapper.

Get the repository's own facts first, from its `AGENTS.md`, its `.sbx/` directory or the overlay: kit, checks, task tracker, and whether the task needs write access.

In the commands, set `repo` to `owner/name` and `task` to a short sandbox name.

## Clone, then create

Mount a fresh clone, not the user's checkout.
A guest can read every file in the mounted directory at `/run/sandbox/source`, including untracked files such as `.env`.

```sh
git clone "https://github.com/$repo.git" "$HOME/.cache/sbx-work/$task"
cd "$HOME/.cache/sbx-work/$task"
```

For commits that are not on GitHub, clone the local repository with `git clone --no-local`.

With a tracked environment:

```sh
sbx env create .sbx/sbxenv.yaml --name "$task"
```

Without one, with `agent` set to `codex` or `claude`:

```sh
sbx create "$agent" --clone . --kit "$HOME/.local/share/sbx-kits/personal-base" --name "$task"
```

The global network policy denies all hosts that no kit declares, so the kit is necessary for GitHub access.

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

```sh
sbx run --name "$task"
```

For a non-interactive worker, use [delegated runs](delegated-runs.md).

## Remove

Fetch guest commits that are not pushed, then remove the sandbox and its token.

```sh
git fetch "sandbox-$task"
sbx rm --force "$task"
```

Check `sbx secret ls` for a token that remains.
Delete the clone only after you have the commits you need.
