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

Use `--profile read` unless the task opens a pull request.
An `author` token may be able to merge to the default branch if that branch needs no approval, so tell the worker not to merge.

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
