# AI checks

Run commands from the repository root.
Use separate paths under `.scratch/` for temporary files and pytest output.

```sh
mkdir -p .scratch
ai_test_run=$(mktemp -d "$PWD/.scratch/ai-test.XXXXXXXX")
mkdir "$ai_test_run/tmp"
export TMPDIR="$ai_test_run/tmp"
```

## Skill metadata

Run the metadata check for the base configuration:

```sh
mise run check:skill-metadata
```

The task uses the PyYAML requirement pinned in [check:skill-metadata](../../.mise/tasks/check/skill-metadata), which is separate from `uv.lock`.
To check a different source and rendered configuration, set `PYYAML_SPEC` to that requirement.
Set `AI_CHEZMOI_SOURCE`, `AI_CHEZMOI_CONFIG`, and `AI_CHEZMOI_DESTINATION` to the intended chezmoi paths.
Set `AI_SOURCE_ROOT` to the source directory that contains the plugin folders.

```sh
chezmoi --source "$AI_CHEZMOI_SOURCE" --config "$AI_CHEZMOI_CONFIG" --destination "$AI_CHEZMOI_DESTINATION" data --format json |
  uv run --frozen --with "$PYYAML_SPEC" python scripts/check_skill_metadata.py --source-root "$AI_SOURCE_ROOT" --host codex --config -
```

Run the check for each configuration that needs coverage.

## Skill content

Run the content check from the repository root:

```sh
mise run check:skill-content
```

The task renders the enabled authored plugins and their local manifest externals in a temporary destination.
It checks the plugin manifests and their skill directories against the rendered catalog.
It checks skill names, frontmatter, and relative Markdown links and images.
It checks all Markdown fences for closure.
It parses tagged Bash, POSIX shell, YAML, TOML, JSON, and Python examples without running them.
It allows TOML examples with Chezmoi template placeholders.
It reports the token count for each `SKILL.md` body and enforces the 5,000-token budget with `o200k_base`.
The first run can download tokenizer data.
The task uses the upstream skill declarations to check manifests without downloading the skill archives.

The task also builds the authored plugins with the [`ai-content` compiler](../python/ai_content/README.md), which `chezmoi apply` does not use yet.
For each host, it compares the built plugins with the packages that the templates render: files, execute bits, the manifest name, description, and author, and the marketplace index.
It also checks the manifests, the skill content, and the Codex display names.
The [temporary catalog converter](../../scripts/authored_catalog_compat.py) gives the compiler the new catalog keys.
See the [Agent Skills specification](https://agentskills.io/specification#progressive-disclosure) and the [chezmoi-skills checks](https://github.com/mkobit/chezmoi-skills/tree/f6ca656c778b5d4792b305a8cf50d4b7e1ea4118/scripts/skills/validate).

## Focused checks

```sh
uv run --frozen ruff check .
uv run --frozen ruff format --check .
uv run --frozen ty check
uv run --frozen pytest -p no:cacheprovider -m 'not integration' --basetemp "$ai_test_run/pytest" tests/integration/test_ai_plugin_folders.py tests/integration/test_ai_skills.py tests/integration/test_ai_environment_fixtures.py src/python/skill_filter/tests/
```

The pytest marker excludes integration tests that inspect deployed targets.
To check that Antigravity receives the authored plugins, use a fresh `--basetemp` path:

```sh
uv run --frozen pytest --basetemp "$ai_test_run/pytest-agy" tests/integration/test_agy_desired_plugins.py
```

## Overlay validation

Build the overlay with its assembly process and run `chezmoi init` with a temporary destination and separate config, cache, and state paths under `.scratch/`.
Run `chezmoi apply --exclude scripts` against that destination to avoid registering temporary paths with host CLIs.
Use `chezmoi diff` to preview changes to the real destination before applying them.
