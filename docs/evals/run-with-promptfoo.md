# Run a skill eval with Promptfoo

Run the Mise task split case to check a skill revision against a synthetic project.
The case uses [Promptfoo's Codex SDK provider](https://www.promptfoo.dev/docs/providers/openai-codex-sdk/) and a deterministic grader.
The launcher uses Git, Mise, Python 3.11 or later, and the exact Node.js and npm versions in [the tool manifest](../../evals/tools/package.json).
For a live trial, use a disposable guest. The grader runs the changed Mise tasks outside the Codex command sandbox, and Promptfoo's workspace copy only separates trials. Keep your home directory and unrelated credentials out of the guest.

1. From the repository root, stage the case and inspect its inputs:

   ```sh
   mise run eval:skill --stage-only
   ```

   The task prints the path to a new run directory under `.scratch/`.
   Its `provenance.json` records the Git commit, the input hashes, and the wrapper hash.
   The case, skill, and dependency lock come from that commit.
   Use `--rev <commit>` to select a different commit that contains these files.
   The stage step does not install packages or contact a model.

2. Sign in to Codex with your personal account:

   ```sh
   mise run eval:skill --login
   ```

   The launcher uses `npm ci` to install the locked eval dependencies and opens Codex sign-in in a dedicated eval profile.
   Reuse this sign-in for later runs.
   Keep the profile local to the guest.

3. Run one trial:

   ```sh
   mise run eval:skill
   ```

   The launcher also records the Node.js, npm, Python, and Mise versions.
   Promptfoo makes a fresh copy of `workspace/` for the trial and writes `results.json` in the run directory.
   The assertion checks the copy before Promptfoo removes it.
   It checks that both task groups moved, both tasks still produce the expected output, and the root setting still works.
   Check the result reason if Promptfoo cannot collect the workspace or start the grader.

The launcher needs package registry access to install its dependencies. The Mise tasks in this case do not download packages.

For another runner, reuse the [case directory](../../evals/mise-writing/split-root-tasks/) and call `python3 grade.py <final-workspace>` against its collected files. Keep the runner's settings and results with that runner.

For feedback that could become a case, see [Review dotfiles sessions for skill evals](../chezmoi-session-evals.md).
