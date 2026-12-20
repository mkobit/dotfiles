# Run a skill eval

Run a portable case to check a skill against a synthetic project.
Use a disposable guest for a live trial. Keep unrelated credentials out of the guest.
Install Git, uv, and the Codex release pinned in the selected revision's
[Codex catalog](../../src/chezmoi/.chezmoidata/bin/codex.toml). The catalog lists download checksums.
uv uses the checkout's lockfile for Python dependencies.
The commands pass `--frozen --isolated` so uv uses the committed `uv.lock` without conflicting with a global `exclude-newer` setting or modifying the shared `.venv`.

1. List the cases and stage one:

   ```sh
   mise run eval:skill --list
   mise run eval:skill --stage-only --case mise-writing/split-root-tasks
   ```

   The tool stages the case, skill, and fixture from `HEAD` by default.
   Add `--rev <commit>` to select a different commit.
   Find the staged files and their hashes in the printed `.scratch/` run directory.
   Staging does not start Codex.

2. Sign in to Codex with your personal account:

   ```sh
   mise run eval:skill --login
   ```

   Reuse the sign-in stored in the dedicated `.scratch/skill-eval-codex/` profile.

3. Run one trial:

   ```sh
   mise run eval:skill --case mise-writing/split-root-tasks
   ```

   To run without Mise, use
   `uv run --frozen --isolated --no-dev --package dotfiles-eval dotfiles-eval --case <case-id>`.
   [Inspect AI](https://inspect.aisi.org.uk/) records the trial with `model="none"`.
   Codex makes the model calls. The grader reads the final workspace and checks the case manifest.

4. Open the score and grader output:

   ```sh
   uv run --frozen --isolated --no-dev --package dotfiles-eval inspect view --log-dir <run-dir>/logs
   ```

   The run directory also contains the final `workspace/`, Codex events in `codex.jsonl`,
   and diagnostics in `codex.stderr`. The command exits with 0 for a pass, 1 for a failed check,
   or 2 for a trial or grader error recorded by Inspect.

Browse the [mise-writing cases](../../src/chezmoi/dot_local/share/agent-plugins/marketplace/exact_plugins/exact_code-writing/exact_skills/.evals/mise-writing/README.md) for an example with fixtures and coverage notes. See [Portable case format](portable-case-format.md) to add a case.
Use [Feedback loop](../../src/chezmoi/dot_local/share/agent-plugins/marketplace/exact_plugins/exact_agent-workflows/exact_skills/exact_feedback-loop/SKILL.md) to design a skill or subagent eval from feedback. This runner stages skills. Use a runner with native role support for a subagent invocation test.
See [Review dotfiles sessions for skill evals](../chezmoi-session-evals.md) to inspect a sampled session.

## Run the original Mise runtime pilot

Use this mode to check that Mise loads the config, runs both tasks, and applies the shared setting.
The pilot executes tasks from the changed files outside the Codex command sandbox.
Use a disposable guest and keep unrelated credentials out of it.

```sh
mise run eval:skill --runtime
```

Add `--rev <commit>` to select a revision that contains both the portable case and the runtime grader.
Add `--stage-only` to inspect the files before running the pilot.
