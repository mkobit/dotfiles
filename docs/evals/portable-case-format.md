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
| `prompt` | One prompt for the agent. |
| `skill.name` | Name of the installed skill. |
| `skill.source` | Git path to the skill directory. It must contain `SKILL.md`. |
| `checks` | One or more check tables. |

The fixture and skill contain regular UTF-8 text files.
Their source directories must not overlap.
The launcher copies the fixture to the trial workspace and the skill to `.agents/skills/<name>/`.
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
| `toml-equals` | The selected value equals `value`. Use a string or a table of strings, including nested tables. |
| `toml-absent` | The TOML file exists and the key path has no value. Omit `value`. |
| `file-executable` | The path is a regular file with at least one POSIX execute bit set. A symlink fails. Omit `key` and `value`. |
| `path-absent` | No entry exists at the path. A file, directory, or symlink fails, even if the symlink target is missing. A missing parent directory passes. Omit `key` and `value`. |
| `response-matches` | The final response text matches the regex `pattern`. |
| `response-absent` | The final response text does not match the regex `pattern`. |

The checks inspect the final workspace and optional `response.txt`. They do not execute changed commands.
An unsupported check type fails preparation.
Case discovery reads committed files. After you commit a new case, use the [run guide](run-skill-eval.md) to list and stage it.

## Check engine

The [check engine](../../src/python/dotfiles_eval/dotfiles_eval/checks.py) decides pass or fail for all runners.
It uses only the Python standard library, runs on Python 3.11 or later, and has its own version number.
The runner uses the engine from the current checkout, not from the case revision.
You can also run it as a script:

```sh
python3 src/python/dotfiles_eval/dotfiles_eval/checks.py <manifest> <workspace> [response-file]
```

It prints a JSON result for each check.
It exits with 0 if all checks pass, 1 if a check fails, or 2 if the check run is invalid.
