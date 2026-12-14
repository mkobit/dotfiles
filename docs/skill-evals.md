# Run a skill eval with Promptfoo

Run the Mise task split case to check a skill revision against a synthetic project.
The case uses [Promptfoo's Codex SDK provider](https://www.promptfoo.dev/docs/providers/openai-codex-sdk/) and a deterministic grader.
Use a disposable guest with a supported Node.js version, npm, Python 3.11 or later, and Mise.
Start from a clean checkout of the skill revision to test.

1. From the repository root, stage the case and skill in a new run directory:

   ```sh
   mkdir -p .scratch
   run=$(mktemp -d "$PWD/.scratch/skill-eval.XXXXXX")
   cp -R evals/mise-writing/split-root-tasks/. "$run/"
   source=src/chezmoi/dot_local/share/agent-plugins/marketplace/exact_plugins/exact_code-writing/exact_skills/exact_mise-writing
   skill="$run/workspace/.agents/skills/mise-writing"
   mkdir -p "$skill/references/config" "$skill/references/tasks" "$run/tmp"
   cp "$source/SKILL.md" "$skill/"
   cp "$source"/exact_references/exact_config/*.md "$skill/references/config/"
   cp "$source"/exact_references/exact_tasks/*.md "$skill/references/tasks/"
   ```

2. Install Promptfoo and its compatible Codex SDK in the run directory. Sign in to your personal account in a dedicated Codex home:

   ```sh
   cd "$run"
   export TMPDIR="$run/tmp"
   export CODEX_HOME="$run/codex-home"
   export PROMPTFOO_CONFIG_DIR="$run/promptfoo-state"
   export PROMPTFOO_DISABLE_TELEMETRY=1
   unset OPENAI_API_KEY CODEX_API_KEY
   npm install --no-save --package-lock=false promptfoo@0.127.0 @openai/codex-sdk@0.169.1
   npx --package @openai/codex@0.169.1 codex login
   ```

   Use the [provider's authentication instructions](https://www.promptfoo.dev/docs/providers/openai-codex-sdk/#authentication-and-environment) if your account or guest needs a different sign-in method.
   Keep the sign-in state and results local.

3. Run one trial:

   ```sh
   npx --no-install promptfoo eval -c promptfooconfig.yaml --no-cache --max-concurrency 1 -o results.json
   ```

   Promptfoo makes a fresh copy of `workspace/` for the trial.
   The assertion checks the copy before Promptfoo removes it.
   It checks that both task groups moved, both tasks still produce the expected output, and the root setting still works.
   The agent's final reply does not determine the verdict.
   Check the result reason if Promptfoo cannot collect the workspace or start the grader.

Run the whole eval inside the guest. A workspace copy separates trials; it does not restrict host file reads.
The grader runs the changed Mise tasks inside the guest, outside the Codex command sandbox.
Limit the guest to the required tools and inference access. Do not mount your home directory or unrelated credentials.
The task split needs no package network access.

For another runner, reuse the [case directory](../evals/mise-writing/split-root-tasks/) and call `python3 grade.py <final-workspace>` against its collected files. Keep the runner's settings and results with that runner.
For a follow-up lockfile case, use a fixture that requests `jq = "1.7.1"` and has no `mise.lock`. Check that the generated lockfile resolves that version and the tool request stays unchanged. Configure package access in the runner profile for that case.

For feedback that could become a case, see [Review dotfiles sessions for skill evals](chezmoi-session-evals.md).
