# AI checks

Run commands from the repository root.
Use separate paths under `.scratch/` for temporary files and pytest output.

```sh
mkdir -p .scratch
ai_test_run=$(mktemp -d "$PWD/.scratch/ai-test.XXXXXXXX")
mkdir "$ai_test_run/tmp"
export TMPDIR="$ai_test_run/tmp"
```

## Skill content

Run the content check from the repository root:

```sh
mise run check:skill-content
```

The task renders the authored sources in a temporary destination and builds them with the [`ai-content` compiler](../python/ai_content/README.md).
For each host, it checks the plugin manifests and that they declare each skill. For Codex, it also checks the quoted display names.
It checks skill names, frontmatter, and relative Markdown links and images.
It checks all Markdown fences for closure.
It parses tagged Bash, POSIX shell, YAML, TOML, JSON, and Python examples without running them.
It allows TOML examples with Chezmoi template placeholders.
It reports the token count for each `SKILL.md` body and enforces the 5,000-token budget with `o200k_base`.
The first run can download tokenizer data.
It does not download upstream skills, so a plugin with only upstream skills is empty here.
See the [Agent Skills specification](https://agentskills.io/specification#progressive-disclosure) and the [chezmoi-skills checks](https://github.com/mkobit/chezmoi-skills/tree/f6ca656c778b5d4792b305a8cf50d4b7e1ea4118/scripts/skills/validate).

## Focused checks

```sh
uv run --frozen ruff check .
uv run --frozen ruff format --check .
uv run --frozen ty check
uv run --frozen pytest -p no:cacheprovider -m 'not integration' --basetemp "$ai_test_run/pytest" tests/integration/test_ai_content_apply.py tests/integration/test_ai_skills.py src/python/ai_content/tests/ src/python/skill_filter/tests/
```

The pytest marker excludes integration tests that inspect deployed targets.
`test_ai_content_apply.py` runs `chezmoi apply` with a temporary home and fake host commands.

## Overlay validation

Build the overlay with its assembly process and run `chezmoi init` with a temporary destination and separate config, cache, and state paths under `.scratch/`.
Run `chezmoi apply --exclude scripts` against that destination to avoid registering temporary paths with host CLIs.
Use `chezmoi diff` to preview changes to the real destination before applying them.
