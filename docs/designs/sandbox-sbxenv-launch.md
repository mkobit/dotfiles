# Launch sandboxes from any repository with a user-level sbxenv file

This document records what a user-level `~/.sbxenv.yaml` can do on **SBX `0.57.0`**, and describes the configuration that chezmoi deploys.
`sbx env` is experimental, so examine these results again after an SBX upgrade.

Each statement has one of these sources:

- **Observed**: a probe on the installed CLI showed it.
- **Documented**: CLI help or the [environment file documentation](https://docs.docker.com/ai/sandboxes/configuration/environment-files/) says it, and no probe checked it.
- **Unverified**: no probe checked it, and no source confirms it.

## Answer

- The user-level file can declare the workspace, the private clone, the default agent, and the default kit.
- **A private clone does not hide the checkout.** The guest can read every file in the mounted directory. See [Guest access to the host checkout](#guest-access-to-the-host-checkout).
- **Do not put `${{ env.projectDir }}` in a command string.** A directory name can then run commands on the host. See [Command injection through projectDir](#command-injection-through-projectdir).
- SBX alone therefore cannot safely find the repository for a token command. Something on the host must read `origin` and give SBX a validated `owner/name` argument.
- SBX cannot make a private clone from a git worktree. `sbx-here` can, because it mounts a staging clone.
- A repository file in `.sbx/` is not discovered. Do not merge it with the user-level file unless it sets `workspace`.

## Deployed configuration

chezmoi deploys these files:

| File | Purpose |
| --- | --- |
| [`~/.sbxenv.yaml`](../../src/chezmoi/dot_sbxenv.yaml) | Defaults for `sbx env` with no path: `codex` and the personal kit. No workspace and no token. |
| [`sbx-here`](../../src/chezmoi/dot_local/bin/executable_sbx-here) | Launch and removal with a token for one repository. |
| [`sbx-launch/sbxenv.yaml`](../../src/chezmoi/dot_local/share/sbx-launch/sbxenv.yaml) | The environment that `sbx-here` passes to SBX. |

## Guest access to the host checkout

With `clone: true`, SBX mounts the host directory read-only at `/run/sandbox/source` as the clone source.
The guest can read every file in it, including untracked and ignored files (**Observed**: a fake `.env` in a scratch repository was readable).
The private clone protects the host files from changes, not from reading.
This applies to each environment file that mounts a checkout, such as the [dotfiles repository file](../../.sbx/sbxenv.yaml).

`sbx-here` therefore never mounts the checkout. It mounts a staging clone in `~/.cache/sbx-here/<sandbox-name>/`:

- A `git fetch` copies the committed history of the current branch. It uses no hardlinks and no alternates, and copies no stash or unreachable object.
- Uncommitted, untracked, and ignored files are not in the staging clone.
- `origin` is `https://github.com/<owner>/<name>.git`, with no credential.
- The fetch uses `git upload-pack`, which [Git documents as safe for an untrusted source](https://git-scm.com/docs/git#_security). `sbx-here` also disables hooks, `fsmonitor`, and lazy fetch.
- Each new sandbox refreshes the staging clone. If a branch cannot fast-forward, the earlier commits stay at `refs/sbx-here/saved/<commit>`.
- An existing sandbox gets no new host commits.

Secrets that are in the committed history are visible to the guest.

### Sandbox commits

The staging clone is the host repository that SBX knows, so sandbox refs go there.
It stays after `sbx-here rm`. Do not delete it before you have the commits.
`sbx-here rm` first fetches the guest branches to new refs under `refs/sbx-here/<sandbox-name>/`, and prints the command that gets them into the checkout.
`sbx-here` prints the fetch commands for a running sandbox at launch.

SBX puts `${{ env.projectDir }}` into a secret command as raw text, and the host shell runs that text.
An earlier version of this document proposed a token command that used `projectDir`. Do not use it.

To reproduce (**Observed**):

1. Make an empty scratch directory as a second `HOME`. In its `.sbxenv.yaml`, set `clone: true` and this secret command:

   ```yaml
   secrets:
     github:
       command: 'echo "projectDir=${{ env.projectDir }}"; exit 1'
   ```

2. Make a git repository in a directory named `probe-env-inj$(touch ${HOME}_sub)`.
3. In that directory, run `sbx env create --force --no-input` with the second `HOME`.

The command substitution in the directory name ran on the host and made the marker file.
The quotation marks around `projectDir` did not stop it.
Single quotation marks cannot make it safe, because a directory name can contain `'` (not probed).

A directory name can come from a clone or an archive.
The plan shows the command text, but a reader can approve it without seeing the problem.

The secret command runs in a new temporary directory on the host (**Observed**).
The probe found no SBX environment variable for the project directory.
A helper therefore cannot find the repository from its own working directory.

## Daily commands

| Step | Command |
| --- | --- |
| Create or join, with a `read` token | `sbx-here` |
| Give write access at creation | `sbx-here --author` |
| Select another agent | `sbx-here --agent claude` |
| Remove the sandbox and its token | `sbx-here rm` |

Run them in any directory of a main checkout or a linked git worktree with a `github.com` `origin`.
`sbx-here` prints the sandbox name, the staging clone, the repository, and the token profile before SBX shows its plan.
It does not pass `--force`.
Use the same `--agent` value for `rm`.
To change the token profile, remove the sandbox first.

## Wrapper

A token for one repository needs `sbx-here`, because SBX cannot read `origin` safely.
The wrapper runs `git` without a shell, permits only a limited set of characters in the staging path and the `owner/name` value, and passes them as `--env-arg` values with a `pattern`.
SBX also accepts no argument list for `command`: it fails with `expected a string, found a sequence` (**Observed**).

The wrapper gives SBX one explicit environment file.
SBX then merges no `~/.sbxenv.yaml` and no repository file.

It refuses:

- A directory that is not in a git repository.
- A submodule, or a `.git` entry that points to a repository that does not link back to the directory.
- A detached `HEAD`.
- Your home directory as the repository root.
- A staging path or an `origin` URL with characters that are not permitted.
- A staging clone with modified, untracked, or ignored files.

## Wrapper probes

These probes used a second `HOME` on SBX `0.57.0`, with a scratch repository.

| Probe | Observed result |
| --- | --- |
| `--env-arg` values with shell characters, a newline, or `xauthor` | SBX rejects them. The pattern matches the full value. |
| `sbx env plan` with the arguments from `sbx-here` | Mounts the staging clone, not the checkout. The plan shows the `read` token command and needs approval. |
| `sbx env plan` with `~/.sbxenv.yaml` alone | Shows `codex` and the personal kit, with no secret. |
| Sandbox creation from a subdirectory, before the staging clone | Creates a private clone and provisions the `read` token secret. The answer `n` leaves no sandbox. |
| `sbx env rm` on a running sandbox | Fails without `--force`. `sbx-here rm` therefore runs `sbx stop` first. |

No probe created a sandbox from a staging clone. The automated tests cover the staging clone with real `git` and a fake `sbx`.
With a second `HOME`, SBX stores secrets under that directory, and the daemon does not use them, so no probe used the token in the guest.

## Tested matrix

All probes used throwaway repositories, sandboxes with the `probe-env-` prefix, and the `shell` agent.
Probes with a changed user-level file used a second `HOME` and left `XDG_STATE_HOME` on the real state directory.

### Discovery and merge

| Command | Observed result |
| --- | --- |
| `sbx env plan` in a repository with no environment file | Uses `~/.sbxenv.yaml` only. |
| The same, with a user file that has only the agent and the kit | The plan has no workspace mount. |
| `sbx env plan .` in that repository | Fails: `no sbxenv.yaml found`. An explicit path skips the user-level file. |
| `sbx env plan` with `./sbxenv.yaml` present | Merges the user-level file, then the repository file. The repository `agent` wins. |
| `sbx env plan` with only `.sbx/sbxenv.yaml` present | Ignores the repository file. |
| `sbx env plan <user file> .sbx/sbxenv.yaml` | Merges both. `projectDir` is the directory of the user file, so the workspace is wrong. |
| `sbx env plan .sbx/sbxenv.yaml <user file>` | `projectDir` is `.sbx/`, so the workspace is wrong. |
| The first merge, with `workspace.path: ..` in the repository file | The workspace is correct. `projectDir` in the user-level secret command still points at the user file directory. |
| `--env-arg repo='a/b; true'` with a `pattern` | Rejected. The pattern must match the full value. |
| A `required: true` argument without `--env-arg` | Fails and names the argument. `sbx env rm` fails the same way. |

### Creation and private clone

| Command | Observed result |
| --- | --- |
| `sbx env create --force` in the main checkout | Creates the sandbox and the host remote `sandbox-<name>`. The host repository is mounted read-only as the clone source. |
| `git branch -a` in the guest | Shows the current branch, and other local host branches as `origin/<branch>`. This includes a branch that a worktree uses. |
| Untracked host file | Not in the clone. |
| `git remote -v` in the guest | `origin` has the host repository `origin` URL. |
| `sbx env create` in a worktree with `clone: true` | Fails: `--clone is not supported when run from a Git worktree`. The `initialize` hook ran first. No sandbox or secret stays. |
| `sbx env create --clone=false` in a worktree | Creates the sandbox, but `git status` fails in the guest. The git directory is outside the mount. |
| `sbx env create --no-input` without `--force` | Fails because the plan is not approved. |
| `command -v mise chezmoi bd gh` in the guest | Finds only `mise`. |

### Token binding

| Command | Observed result |
| --- | --- |
| `secrets.github.command` in the environment file | Creates a secret with the sandbox scope. `sbx secret ls` shows `(stored)`. |
| `GH_TOKEN` in the guest | The value is the placeholder `proxy-managed`. |
| `GET /installation/repositories` from the guest, with a `read` token from the helper | Returns one repository, the one in `--repo`. |
| `refresh: on-demand` with a command that records each run | The command runs at creation and again when the guest sends requests. |
| `sbx env create` from a subdirectory with `clone: true` | Fails: `--clone requires a Git repository`. The secret command does not run. |
| A secret command that exits with an error | Creation stops. No sandbox or secret stays. |
| `env.args` and `env.projectDir` in the command | SBX puts the values into the command text. The plan shows the result. |

The default `refresh` value is 55 minutes (documented).
The probes did not wait for a real token to expire.

### Lifecycle hooks and removal

| Command | Observed result |
| --- | --- |
| `initialize` | Runs at each creation attempt, before SBX checks the workspace. It did not run for `sbx env exec`. Documented: it also runs for each `env run`. |
| `postCreate` | Runs one time after a successful creation. |
| `preRemove` | Runs during `sbx env rm`. |
| `sbx env rm --force` | Removes the sandbox, the sandbox secret, and the `sandbox-<name>` remote. |
| Host repository after removal | Keeps `refs/sandboxes/<name>/*`. |
| `sbx env exec` with a different user-level file | Refuses to use the sandbox. |

Documented: `sbx env rm` keeps credential bindings unless you give `--prune-bindings`.

## What SBX cannot do

- Make a private clone from a git worktree.
- Discover `.sbx/sbxenv.yaml` without a path.
- Merge the user-level file when you give a path, unless you give the user-level file as a path too.
- Set `projectDir` to the current directory when the first explicit file is in a different directory.
- Expand environment variables or a repository name. Only `args`, `projectDir`, and `fileDir` are available.
- Give a user-level default that a repository file cannot override.

## Safety limits

- A repository `sbxenv.yaml` can add host commands, mounts, and secrets, or replace values in the user file.
  `sbx-here` does not use it. `sbx env` with no path does.
  Read the plan, and do not use `--force` in a repository that you do not trust.
- Never put `${{ env.projectDir }}` in a command string.
  Only put an argument there if a `pattern` limits it to safe characters.
- `sbx-here` passes the repository name as a fixed argument, so a refresh does not read `origin` again.
- The guest can read every file in a mounted checkout. See [Guest access to the host checkout](#guest-access-to-the-host-checkout).
- The `author` profile permits writes to the repository.
  It does not prevent a merge to the default branch.
  Use repository rules for that, as in [the GitHub App design](sandbox-github-app.md).
- On the probe host, SBX reported that it has no keychain and keeps secrets on disk with file permissions.

## Repositories that have their own environment file

Use the repository file alone, for example `sbx env run .sbx/sbxenv.yaml`.
Such a file must declare its own `workspace`, kits, and token command, because it gets no user-level defaults.
The [dotfiles repository file](../../.sbx/sbxenv.yaml) declares a workspace and a kit, but no token command.

## Unverified

- A sandbox that SBX creates from a staging clone, including a launch from a git worktree.
- The fetch of guest commits before removal, and what SBX writes to `refs/sandboxes/` in the staging clone.
- The token from `sbx-here` in the guest: the repository list and the permissions.
- `--profile author` minting.
- `sbx-here rm` for a sandbox that was created with `--author`.
- A repository that the App cannot access. The failed-command probe suggests that creation stops.
- Whether the guest can read untracked host files through the read-only source mount.
- A push or pull request from the guest with the injected token.
- Agents other than `shell`, and agent argument forwarding after `--`.
- A merged creation with both the personal kit and a repository kit.
