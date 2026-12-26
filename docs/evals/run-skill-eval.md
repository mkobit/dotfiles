# Run a skill eval

Run a portable case to check a skill against a synthetic project.
Use a disposable guest for a live trial. Keep unrelated credentials out of the guest.
The `--guest` option creates and deletes the guest for you. See [Guest trials](#guest-trials).
See [Membership logins in guests](guest-logins.md) for the guest type that works with each agent.
Install Git and uv. For a trial on the host, also install the runner CLI: Codex CLI (default, pinned in the selected revision's [Codex catalog](../../src/chezmoi/.chezmoidata/bin/codex.toml)) or Antigravity CLI (`agy`). In a guest, the agent CLI comes from the guest image.
The default case, `mise-writing/split-root-tasks`, has [command checks](#command-checks), so it needs OpenShell also when the agent runs on the host.
The runner records the Codex version that ran as `codex_version_actual` in `provenance.json`, and warns if it is not the catalog version.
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

   - **Codex CLI (default):** sign in with the dedicated `.scratch/skill-eval-codex/` profile:

     ```sh
     mise run eval:skill --login
     ```

   - **Claude Code (`--runner claude`):** set up the [Claude Code provider](../openshell-bootstrap.md#provision-the-claude-code-provider) one time on the host. Do not log in inside the guest.

   - **Antigravity CLI (`--runner agy`):** reuse your existing `agy login` session.

3. Run one trial:

   ```sh
   mise run eval:skill --case mise-writing/split-root-tasks
   mise run eval:skill --guest sbx --case mise-writing/split-root-tasks --model <model> --effort medium
   mise run eval:skill --runner agy --case mise-writing/split-root-tasks
   ```

   To run without Mise, use
   `uv run --frozen --isolated --no-dev --package dotfiles-eval dotfiles-eval --case <case-id>`.
   `--runner` defaults to `codex` (no environment variable override).
   `--model` and `--effort` (`none`, `low`, `medium`, `high`, `xhigh`, `max`) work with all runners. A runner or a model can permit fewer effort levels.
   Without them, the agent uses its default, which can change between trials. Set both when you compare trials.
   Each user turn has a limit of 600 seconds. A turn that takes longer is a runner error.
   [Inspect AI](https://inspect.aisi.org.uk/) records the trial with `model="none"`.
   The selected CLI makes the model calls. The [check engine](portable-case-format.md#check-engine) checks the final workspace and, when `response.txt` exists, the final response text.

   On the host, Codex runs in its own sandbox with no network access. Use a guest for a case that needs the network.
   Codex web search is off on the host and in a guest.

   `agy` runs from a temporary workspace copy outside the repository so it does not load the repository's `AGENTS.md`.
   Headless `agy` denies a shell command that needs approval.
   If `agy` denies an action, the trial is a runner error (exit 2) that names the action, not a failed check.
   Do not set `toolPermission: proceed-in-sandbox` to prevent this on the host. With `agy` 1.6.1, a command in its terminal sandbox could write to the home directory but not to the trial workspace.
   `agy` still loads global skills and rules from `~/.gemini/antigravity-cli/skills/`, `~/.gemini/config/plugins/*/skills/`, and `RULE[user_global]`, and reports quota `remaining_fraction` deltas via `agy usage --json` instead of USD cost.

4. Open the score and the result of each check:

   ```sh
   uv run --frozen --isolated --no-dev --package dotfiles-eval inspect view --log-dir <run-dir>/logs
   ```

   The run directory has `provenance.json`, the staged `workspace/`, and one directory for each trial, such as `trials/1/`.
   A trial directory contains the final `workspace/`, `response.txt` (the final answer, if there is one), and `agy.jsonl` / `agy.stderr` (or `codex.jsonl` / `codex.stderr` for Codex, or `claude.jsonl` / `claude.stderr` for Claude Code).
   Later [user turns](portable-case-format.md#user-turns) have their own files, such as `codex.turn-2.jsonl`.
   `turns/1/` and the directories after it keep what the [check engine](portable-case-format.md#check-engine) reads for each turn.
   A case with [mocked commands](portable-case-format.md#mocked-commands) also has `calls.jsonl`. A guest trial has its network log, `sbx-policy-log.json` or `openshell.log`.
   A case with [command checks](#command-checks) also has `guest-commands/` with the results and one directory for each check guest.
   The directory name is the number of the first command in that guest, and the directory has the network log, such as `guest-commands/1/openshell.log`.
   After a command that reaches its time limit, the next command gets a new guest.
   `provenance.json` records the version and SHA-256 of the check engine.
   The command prints a short [trial record](#trial-record).
   It exits with 0 for a pass, 1 for a failed check, or 2 for a trial error or an invalid check run.
   See [Repeated trials](#repeated-trials) to run a case more than one time.

## Repeated trials

One trial does not show how reliable a behavior is. Use `--trials` to run the case more times.

```sh
mise run eval:skill --guest sbx --case mise-writing/split-root-tasks --trials 3 --retries 1
```

Each trial starts from the staged files in its own directory and, with `--guest`, in its own guest.
At most three trials run at the same time. This limit includes the trials of all [comparison arms](#compare-versions-of-a-skill).

`--retries` runs a trial again after a runner error, for example a guest that did not start. The default is 0.
A failed check is a result, so it has no retry. A retry keeps the files of the failed attempt and uses a new directory, such as `trials/2-retry-1/`.

The report gives the number of trials that passed, the number of runner errors, and the pass count of each check.
A trial that ends with a runner error is not in the pass counts.
The command exits with 0 if all trials passed, 2 if a trial has a runner error after its retries, or 1 if a check failed in a trial.

### Usage limits

If Codex or Claude Code reports that the account has no more usage, the run starts no more trials and no more retries, in all arms.
Trials that already run can finish, and completed results stay in the report.
A trial that stopped at the limit, or that lost its retry, is a runner error, so the command exits with 2.

The report gives the message of the agent, the trials that did not start, and the reset time if the message has one.
The reset time is in the time zone of the agent's environment, which can be different in a guest.
A short server throttle is a normal runner error and does not stop the run. The runner does not detect a usage limit of `agy`.

## Compare versions of a skill

`--compare` runs one or more other arms next to the candidate, which is the skill at `--rev`.
All arms use the same case, fixture, agent, and options. Only the staged skill differs. Each arm runs the number of trials in `--trials`.

| Value | Skill in the arm | What it shows |
| --- | --- | --- |
| A Git revision, such as `origin/main` | The skill at that revision | The effect of a change to the skill |
| `without-skill` | None | If the model needs the skill |
| `same` | The candidate | The differences that occur with no change |

```sh
mise run eval:skill --guest sbx --case mise-writing/default-project-layout --trials 3 --compare without-skill --compare same
```

Before a trial starts, the command stops if a revision in `--compare` has the same skill files as the candidate, or if two values select the same arm.

The report gives the pass count of each arm, the checks with a different pass count, and the median turns, tool calls, tokens, and seconds.
Compare a difference with the difference that `same` shows before you call it an effect. A small number of trials shows only large effects.
Runner errors are not in the medians.

A prompt that names the skill also names it in the `without-skill` arm. The agent can then use time to look for the skill.

The files of an arm are in `arms/<arm>/`, with the same layout as the run directory.
The exit status uses the checks of the candidate only, because other arms can fail as expected. A runner error in any arm gives 2.

## Guest trials

`--guest` selects the boundary around the agent. The default is `none`, which runs the agent on the host.

| Runner | Supported `--guest` values |
| --- | --- |
| `codex` | `none`, `sbx` |
| `claude` | `openshell` |
| `agy` | `none` |

Claude Code has no host mode, because it would load your personal skills and rules. You must give `--guest openshell`.

```sh
mise run eval:skill --guest sbx --case mise-writing/split-root-tasks
mise run eval:skill --runner claude --guest openshell --case mise-writing/split-root-tasks
```

First set up the [login for the guest](guest-logins.md) on the host. You do not need `--login`.
The OpenShell guest also needs the gateway and the `dotfiles-openshell-sandbox:local` image from the [OpenShell setup](../openshell-bootstrap.md).

Claude Code gets a new profile that links only the staged skills. Its built-in skills stay available.
The runner disables its web search and web fetch tools, because the Claude API runs web searches outside the guest network policy.

For each trial, the runner:

1. Creates a new guest with a name that starts with `eval-` and has no host mount.
2. Copies the staged workspace into the guest.
3. Runs the agent. Only in a guest, the agent runs without its own sandbox and approvals.
4. Copies the final workspace out for the checks.
5. Saves the network log in the trial directory and deletes the guest.

The runner does not copy the host environment into the guest, and it does not answer approval requests.
A guest failure is a runner error (exit 2). If the runner cannot delete a guest, it prints the guest name and the command to remove it.
The runner also deletes its guests after Ctrl-C, SIGTERM, or a closed terminal. In a host trial, it kills the agent and its child processes.
SIGKILL or a stopped computer leaves the guests. Then check `sbx ls` or `openshell sandbox list -g openshell-microvm` for `eval-` guests.

## Command checks

A case with a [`guest-command` check](portable-case-format.md#commands-in-a-guest) needs the gateway and the `dotfiles-openshell-sandbox:local` image from the [OpenShell setup](../openshell-bootstrap.md).
This applies to each runner and each `--guest` value, because the commands never run on the host or in the guest of the agent.
If OpenShell is not ready, the run stops before the agent starts.

After the agent is done, the runner creates a guest with no provider and the [policy for command checks](../../src/openshell/policies/evals/check-command.yaml), runs the commands, and deletes the guest.
A stop signal also deletes this guest. If the agent runs on the host, the signal stops the agent too.

## Trial record

Each trial that starts keeps one record in the Inspect log, in the sample store with the key `trial_record`.
The [record model](../../src/python/dotfiles_eval/dotfiles_eval/record.py) defines it.
A field has the same meaning for all runners.
`null` means that the runner cannot report the value. It does not mean zero.

| Field | Definition |
| --- | --- |
| `outcome` | `pass`, `fail`, or `runner_error`. |
| `arm` | `candidate`, or the name of the [comparison arm](#compare-versions-of-a-skill). |
| `directory` | The directory of the trial, relative to the run directory. |
| `error` | The reason for a runner error. |
| `checks` | The key, result, and reason of each check. `null` if the checks did not run. |
| `turn_records` | The values of each user turn: error, calls, tokens, duration, `skill_read`, `skills_loaded`, response, and session ID. The other fields cover all turns. |
| `session_id` | The agent session that the runner resumes for the next turn. |
| `turns` | Completed prompt turns. It is not the number of model calls. |
| `tool_calls` | Actions, such as commands and file changes. A wrapper around an action is not a second call. |
| `failed_calls` | Actions that failed or that the agent declined. A failed command is not a runner error. `null` for `agy`. |
| `tokens` | Input, cached input, cache write input, output, and reasoning output. Input includes cached tokens. Output includes reasoning tokens. |
| `duration_seconds` | Time that the runner measured for the trial or the turn. It does not include the creation of the guest. |
| `skill_read` | Whether the agent read the staged `SKILL.md` of the skill under test. |
| `skills_loaded` | The names of all staged skills that the agent read, including the [alternatives](portable-case-format.md#alternative-skills). An empty list is inconclusive. |
| `final_response` | The final answer of the last turn. |
| `boundary` | `none`, `sbx`, or `openshell`. |
| `boundary_version` | Version of the guest tool. `null` on the host. |
| `agent_version` | Version of the agent command that ran. |
| `models` | The models that the main agent used. Models of subagents are not in the list. |
| `selected_model`, `selected_effort` | The values of `--model` and `--effort`. `null` means the default of the agent. |
| `denied_requests` | Host, reason, and count of each denied network request. `null` on the host, or if the runner cannot read the log. |
| `mock_calls` | The command and arguments of each call to a [mocked command](portable-case-format.md#mocked-commands). `null` if the case has no mocks. |

After a runner error, the record contains only what the runner saw before the error.
The counts, `skill_read`, and `skills_loaded` can then be incomplete.
For Codex, a runner error includes an empty stream, a line that is not JSON, no completed turn, a failed turn, and a nonzero exit status.
For Claude Code, it includes the same stream and exit problems, and a result event that reports an error.

The runner finds `skill_read` and `skills_loaded` in the event stream:

- **Codex:** a command names `.agents/skills/<name>/SKILL.md`, and its output contains a line of that file that has eight or more characters.
- **`agy`:** a `read_file` step reads that path, or a command passes the Codex test.
- **Claude Code:** the `Skill` tool loads a staged skill, or a file read or command passes the Codex test.

A value of `false`, or a name that is not in `skills_loaded`, means that the runner saw no such read.
The runner can miss other reads, for example `cd` into the skill directory and then `cat SKILL.md`, output with changed text, or a skill that the agent loads without a tool call.

Browse the [mise-writing cases](../../src/chezmoi/dot_local/share/dotfiles-ai/exact_authored/exact_dotfiles/exact_code-writing/exact_skills/.evals/mise-writing/README.md) for an example with fixtures and coverage notes. See [Portable case format](portable-case-format.md) to add a case.
Use [Feedback loop](../../src/chezmoi/dot_local/share/dotfiles-ai/exact_authored/exact_dotfiles/exact_agent-workflows/exact_skills/exact_feedback-loop/SKILL.md) to design a skill or subagent eval from feedback. This runner stages skills. Use a runner with native role support for a subagent invocation test.
See [Review dotfiles sessions for skill evals](../chezmoi-session-evals.md) to inspect a sampled session.
