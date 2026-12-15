# Portable case format

Each case has a `case.toml` manifest and a `workspace/` directory under `evals/`.
Use synthetic fixtures and prompts that work with any runner that supports this format.
The case ID is the directory path relative to `evals/`.
Use lowercase letters, digits, and hyphens in each part of the case ID.
See the [task split case](../../evals/mise-writing/split-root-tasks/case.toml) for an example.
The [case model](../../src/python/dotfiles_eval/dotfiles_eval/grading.py) defines the schema.
Print its JSON Schema with
`uv run --locked --no-dev --package dotfiles-eval python -m dotfiles_eval.grading --schema`.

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

Each check has a `type`, a workspace-relative `file`, and a `key` array.
Each key part selects a table entry by name or an array entry by zero-based index.
A missing, invalid, or linked file fails the check.

| Check type | Pass condition |
| --- | --- |
| `toml-equals` | The selected value equals `value`. Use a string or a table of strings, including nested tables. |
| `toml-absent` | The TOML file exists and the key path has no value. Omit `value`. |

The checks read the final files. They do not execute changed commands.
An unsupported check type fails preparation.
Case discovery reads committed files. After you commit a new case, use the [run guide](run-with-promptfoo.md) to list and stage it.
