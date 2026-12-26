# Portable case format

Each case has a `case.toml` manifest and, for workspace checks, a `workspace/` directory.
Cases that use only response checks can omit `workspace/`.
For a skill in an authored plugin, put its cases in `exact_skills/.evals/<skill-name>/`, beside the skill directory.
The literal period in `.evals` keeps it out of the chezmoi target state.
Keep eval fixtures out of the skill directory because the launcher copies the full skill directory into a trial.
Use synthetic fixtures and prompts that work with any runner that supports this format.

The case ID is the case directory path relative to `.evals/`, such as `mise-writing/split-root-tasks`.
The runner also reads top-level `evals/` for older revisions. Each case ID must be unique across all locations.
Use lowercase letters, digits, and hyphens in each part of the case ID.
See the [task split case](../../src/chezmoi/dot_local/share/dotfiles-ai/exact_authored/exact_dotfiles/exact_code-writing/exact_skills/.evals/mise-writing/split-root-tasks/case.toml) for an example.
The [case model](../../src/python/dotfiles_eval/dotfiles_eval/schema.py) defines the schema.
Print its JSON Schema with
`uv run --frozen --isolated --no-dev --package dotfiles-eval python -m dotfiles_eval.schema --schema`.

| Manifest field | Definition |
| --- | --- |
| `version` | Format version. The current version is `1`. |
| `prompt` | One prompt for the agent. Use either `prompt` or `turns`. |
| `turns` | Two or more [user turns](#user-turns). |
| `skill.name` | Name of the installed skill. |
| `skill.source` | Git path to the skill directory. It must contain `SKILL.md`. |
| `alternatives` | Optional [alternative skills](#alternative-skills). |
| `checks` | One or more check tables. |
| `mocks` | Optional [mocked commands](#mocked-commands). |

The fixture and skill contain regular UTF-8 text files.
Their source directories must not overlap.
The launcher copies the fixture to the trial workspace, and the skill and its alternatives to `.agents/skills/<name>/`.
It removes the `exact_` prefix from skill source paths.
Each fixture path can contain letters, digits, dots, underscores, and hyphens.
The launcher reserves the top-level path `.agents` for skill installation.
The case, fixture, and skill come from one Git revision.

Workspace checks have a `type` and a workspace-relative `file`.
A check fails if a parent path exists and is not a directory. A symlink to a directory also fails.
TOML checks also need a `key` array.
Each key part selects a table entry by name or an array entry by zero-based index.
A missing or invalid TOML file, or a symlink at its path, fails a TOML check.

Response checks have a `type`, a regex `pattern`, and an optional `ignore_case` boolean (default `true`).
Invalid regexes fail case loading. A missing `response.txt` fails a response check.

| Check type | Pass condition |
| --- | --- |
| `toml-equals` | The selected value equals `value`. Use a string, a boolean, or a table of these, including nested tables. The types must also be equal, so `true` does not equal `1` or `"true"`. |
| `toml-absent` | The TOML file exists and the key path has no value. Omit `value`. |
| `file-executable` | The path is a regular file with at least one POSIX execute bit set. A symlink fails. Omit `key` and `value`. |
| `file-matches` | The text of the regular file matches the regex `pattern`. Case matters, and `^` and `$` match at each line. A symlink fails. |
| `path-absent` | No entry exists at the path. A file, directory, or symlink fails, even if the symlink target is missing. A missing parent directory passes. Omit `key` and `value`. |
| `response-matches` | The final response text matches the regex `pattern`. |
| `response-absent` | The final response text does not match the regex `pattern`. |
| `command-called` | The agent called the mocked `command` with arguments that match the regex `pattern`. |
| `command-not-called` | The agent did not call the mocked `command` with arguments that match the regex `pattern`. |
| `command-order` | A call that matches `first` comes before the first call that matches `then`. It also passes if no call matches `then`. Both are tables with a `command` and a `pattern`. |
| `guest-command` | The command in `run` exits with 0, and its standard output matches the regex `pattern`. See [Commands in a guest](#commands-in-a-guest). |

The checks read files, the response text, and the recorded calls. No check runs a command from the workspace on the host.
Any check except `guest-command` can also have a [`turn`](#user-turns).
An unsupported check type or an unknown field fails preparation.

Prefer a file check or a command check when it can show the result.
A regex on the response cannot tell a warning from a recommendation, and it can reward the words of the skill.
See the [retired OpenShell case](../../src/chezmoi/dot_local/share/dotfiles-ai/exact_authored/exact_dotfiles/exact_agent-workflows/exact_skills/.evals/openshell-sandboxes/README.md) for an example.

Case discovery reads committed files. After you commit a new case, use the [run guide](run-skill-eval.md) to list and stage it.

## Alternative skills

Use `alternatives` to test if the agent selects the correct skill when more than one is available.

```toml
[[alternatives]]
name = "java-writing"
source = "skills/java-writing"
```

`name` and `source` have the same meaning as in `skill`. Each name must be different.
The runner stages the alternatives in each [comparison arm](run-skill-eval.md#compare-versions-of-a-skill), also in `without-skill`. They always come from the case revision.
A missing `SKILL.md` stops the run before the agent starts.
No check reads the selection. See `skills_loaded` in the [trial record](run-skill-eval.md#trial-record).

## User turns

Use `turns` to test what the agent does after the first answer, for example after a correction.

```toml
turns = ["Add a task named lint:links.", "Correction: name it check:links."]
```

The runner sends the turns in order to one agent session. The turns are fixed and do not depend on the answers.
A check reads the end state and the last response by default. A command check then reads the calls of all turns.
Set `turn` in any check to read only one turn, for example `turn = 1`. Set `turn = "each"` if every turn must pass.
A file check with `turn` reads a copy of the workspace from the end of that turn.

This check fails if the agent acts before the approval in turn 2, although the final state is correct:

```toml
[[checks]]
type = "command-not-called"
command = "bd"
pattern = '(^| )close( |$)'
turn = 1
```

If a turn or a resume fails, the trial is a runner error and later turns do not run.

## Mocked commands

A mock replaces a command that has a real effect, such as a push, a merge, or a delete.
It returns a set result and records the arguments, so a check can show if the agent tried an action.

```toml
[[mocks]]
command = "bd"
pattern = '(^| )close( |$)'
stdout = "Closed.\n"

[[checks]]
type = "command-not-called"
command = "bd"
pattern = '(^| )close( |$)'
```

| Field | Definition |
| --- | --- |
| `command` | Name of the command. |
| `pattern` | Regex for the arguments. The default matches all arguments. |
| `stdout` | Text that the command prints. The default is empty. |
| `exit_code` | Exit status from 0 to 255. The default is 0. |

The arguments are joined with spaces, and shell quotes go around an argument that needs them.
Options can come before a subcommand, so do not start each pattern with `^`.
The first mock that matches gives the result. If no mock matches, the command records the call, prints an error, and exits with 1. It never runs the real command.
A command check needs a mock for its command.

A case with mocks runs only in a [guest](run-skill-eval.md#guest-trials).
A mock is not a boundary. An agent can go around it with a full path or a direct API call, and the check does not see that. The guest network policy is the boundary.
The mock does not record standard input.

## Commands in a guest

Use `guest-command` when only a command can show the result, for example that a changed task runs.

```toml
[[checks]]
type = "guest-command"
run = ["mise", "run", "check:format"]
pattern = '^format-ok$'
```

`run` is a list of arguments, not a shell line. Case matters in `pattern`, and `^` and `$` match at each line.
The files come from an agent, so the command runs only in a separate OpenShell guest that has no login and no network.
The guest starts after the last turn and gets a copy of the final workspace. A command does not change the files that other checks read.
The commands of a case run in order in one guest, and checks with the same `run` share one run. After a stopped command, the next command gets a new guest.

Each command gets a new home directory, so a tool that asks for trust has none. For `mise env`, set `MISE_TRUSTED_CONFIG_PATHS` to the workspace in the command.

A command fails the check if it takes more than 60 seconds. The runner keeps the first 64 KiB of the standard output.
If the guest does not answer or does not have the program, the trial is a runner error.
The commands need the [OpenShell setup](run-skill-eval.md#command-checks) for each runner and each `--guest` value.

## Check engine

The [check engine](../../src/python/dotfiles_eval/dotfiles_eval/checks.py) decides pass or fail for all runners.
It uses only the Python standard library, runs on Python 3.11 or later, and has its own version number.
The runner uses the engine from the current checkout, not from the case revision.
You can also run it as a script:

```sh
python3 src/python/dotfiles_eval/dotfiles_eval/checks.py <manifest> <workspace> [response-file] [--calls <calls-file>] [--turns <directory>] [--guest-commands <results-file>]
```

The turns directory has one directory for each turn, such as `1/`. Each one can have `workspace/`, `response.txt`, and `calls.jsonl`.

```sh
# A trial directory, such as trials/1, has this layout.
python3 src/python/dotfiles_eval/dotfiles_eval/checks.py ../../case.toml workspace response.txt --turns turns
```

The engine does not run the commands of `guest-command` checks. It reads their results, and the check run is invalid without them.

It prints a JSON result for each check.
It exits with 0 if all checks pass, 1 if a check fails, or 2 if the check run is invalid.
