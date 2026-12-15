# Run a skill eval with Promptfoo

Run a portable case to check a skill against a synthetic project.
This repository owns the prompt, fixture, and expected results in [each case](portable-case-format.md).
Run `mise run eval:skill` from this checkout to use the locked version of the `dotfiles-eval` tool.
If the tool is already installed, you can also run `dotfiles-eval` from this checkout.
To run the locked tool directly through uv, use
`uv run --locked --no-dev --package dotfiles-eval dotfiles-eval --case <case-id>`.
The tool uses Git, uv, Python 3.14, and the exact versions in
[the tool manifest](../../evals/tools/package.json).
Use a disposable guest for a live trial. Keep unrelated credentials out of the guest.
The case uses [Promptfoo's Codex SDK provider](https://www.promptfoo.dev/docs/providers/openai-codex-sdk/).
Promptfoo copies the workspace for each trial.

1. List the cases, then stage one:

   ```sh
   mise run eval:skill --list
   mise run eval:skill --stage-only --case mise-writing/split-root-tasks
   ```

   The task prints the path to a new run directory under `.scratch/`.
   Its `provenance.json` records the Git commit and the input and launcher hashes.
   The case, skill, and dependency lock come from that commit.
   The tool reads cases from `HEAD` by default. Use `--rev <commit>` to select another revision.
   uv installs the locked Python dependencies if needed.
   Staging needs no npm install or model access.

2. Sign in to Codex with your personal account:

   ```sh
   mise run eval:skill --login
   ```

   The launcher uses `npm ci` to install the locked eval dependencies and opens Codex sign-in in a dedicated eval profile.
   Reuse this sign-in for later runs.
   Keep the profile local to the guest.

3. Run one trial:

   ```sh
   mise run eval:skill --case mise-writing/split-root-tasks
   ```

   Promptfoo writes `results.json` in the run directory.
   The grader reads the final workspace and checks the values in the case manifest.
   It does not execute tasks from the files the agent changes.
   Check the result reason if Promptfoo cannot collect the workspace or start the grader.

The launcher needs registry access to install its locked dependencies.
See [Portable case format](portable-case-format.md) for the case files and supported checks.

For feedback that could become a case, see [Review dotfiles sessions for skill evals](../chezmoi-session-evals.md).

## Run the original Mise runtime pilot

Use this mode to check that Mise loads the config, runs both tasks, and applies the shared setting.
The pilot executes tasks from the changed files outside the Codex command sandbox.
Use a disposable guest and keep unrelated credentials out of it.

```sh
mise run eval:skill --runtime
```

Add `--rev <commit>` to use the pilot from an older revision.
Add `--stage-only` to inspect the files before running the pilot.
