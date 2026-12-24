# Run a skill eval

Run a portable case to check a skill against a synthetic project.
Use a disposable guest for a live trial. Keep unrelated credentials out of the guest.
See [Membership logins in guests](guest-logins.md) for the guest type that works with each agent.
Install Git, uv, and the runner CLI you want to use: Antigravity CLI (`agy`, default) or Codex CLI (pinned in the selected revision's [Codex catalog](../../src/chezmoi/.chezmoidata/bin/codex.toml)).
The runner warns and records `codex_version_actual` in `provenance.json` when the installed Codex version differs from the catalog.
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
   Staging does not start the agent runner.

2. Sign in to the selected runner:

   - **Antigravity CLI (`agy`, default):** reuse your existing `agy login` session.
   - **Codex CLI (`--runner codex`):** sign in with the dedicated `.scratch/skill-eval-codex/` profile:

     ```sh
     mise run eval:skill --runner codex --login
     ```

3. Run one trial:

   ```sh
   mise run eval:skill --case mise-writing/split-root-tasks
   mise run eval:skill --case openshell-sandboxes/no-git-bundle-handoff --model gemini-helium-medium --effort medium
   mise run eval:skill --runner codex --case mise-writing/split-root-tasks
   ```

   To run without Mise, use
   `uv run --frozen --isolated --no-dev --package dotfiles-eval dotfiles-eval --case <case-id>`.
   `--runner` defaults to `agy` (no environment variable override).
   `--model` and `--effort` (`none`, `low`, `medium`, `high`, `xhigh`, `max`) apply only to `--runner agy`.
   [Inspect AI](https://inspect.aisi.org.uk/) records the trial with `model="none"`.
   The selected CLI makes the model calls. The [check engine](portable-case-format.md#check-engine) checks the final workspace and, when `response.txt` exists, the final response text.

   `agy` runs from a temporary workspace copy outside the repository so it does not load the repository's `AGENTS.md`.
   Headless `agy` denies a shell command that needs approval.
   If `agy` denies an action, the trial is a runner error (exit 2) that names the action, not a failed check.
   Do not set `toolPermission: proceed-in-sandbox` to prevent this on the host. With `agy` 1.6.1, a command in its terminal sandbox could write to the home directory but not to the trial workspace.
   `agy` still loads global skills and rules from `~/.gemini/antigravity-cli/skills/`, `~/.gemini/config/plugins/*/skills/`, and `RULE[user_global]`, and reports quota `remaining_fraction` deltas via `agy usage --json` instead of USD cost.

4. Open the score and the result of each check:

   ```sh
   uv run --frozen --isolated --no-dev --package dotfiles-eval inspect view --log-dir <run-dir>/logs
   ```

   The run directory also contains the final `workspace/`, `provenance.json`, `agy.jsonl` / `agy.stderr` / `response.txt` (or `codex.jsonl` / `codex.stderr` for Codex).
   `provenance.json` records the version and SHA-256 of the check engine.
   The command exits with 0 for a pass, 1 for a failed check, or 2 for a trial error or an invalid check run.

Browse the [mise-writing cases](../../src/chezmoi/dot_local/share/dotfiles-ai/exact_authored/exact_dotfiles/exact_code-writing/exact_skills/.evals/mise-writing/README.md) for an example with fixtures and coverage notes. See [Portable case format](portable-case-format.md) to add a case.
Use [Feedback loop](../../src/chezmoi/dot_local/share/dotfiles-ai/exact_authored/exact_dotfiles/exact_agent-workflows/exact_skills/exact_feedback-loop/SKILL.md) to design a skill or subagent eval from feedback. This runner stages skills. Use a runner with native role support for a subagent invocation test.
See [Review dotfiles sessions for skill evals](../chezmoi-session-evals.md) to inspect a sampled session.
