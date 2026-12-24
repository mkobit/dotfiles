# Use Inspect AI to run skill evals

## Context

The skill eval runner uses [Inspect AI](https://inspect.aisi.org.uk/) for one sample, one score, and a log file.
Planned work needs repeated trials, runner-error handling, comparisons, and disposable guests.
Inspect already has most of these features.

All agents must use membership logins, not API keys.

## Decision

Inspect runs the trials and keeps the results.
This repository keeps the case format, the checks, and a small adapter for each agent command.

| Need | Inspect supplies | This repository keeps |
| --- | --- | --- |
| Case list | A dataset with one sample for each case | Case discovery from Git and `--list`, because Inspect lists tasks, not our cases |
| Repeats | `epochs` and reducers, such as `at_least(2)` | Nothing |
| Runner errors | `retry_on_error` and `fail_on_error`; samples with errors get no score | The rule that says what a runner error is, for example a denied command |
| Checks | A score that holds one value for each check | The check engine |
| Report | Logs, `inspect view`, and the log API | A small comparison of arms |
| Guest | The sandbox extension: start, run, copy files, clean up | One extension for SBX and one for OpenShell |
| Approval | Not used | The guest boundary and mocked tools |

Do not use these features:

- **`inspect_swe` agents.** They send model calls through Inspect, which needs a model provider with its own credentials. The [Inspect SWE documentation](https://meridianlabs-ai.github.io/inspect_swe/) describes no membership login. Our adapters run the agent commands directly.
- **Inspect approval.** It [approves tool calls that Inspect makes](https://inspect.aisi.org.uk/approval.html). Codex, Claude Code, and `agy` run their own tools, so Inspect does not see those calls first.
- **Eval sets.** They [retry up to 10 times by default](https://inspect.aisi.org.uk/eval-sets.html) and are for large runs. Add them only if one `eval()` call is not sufficient.
- **Log data frames.** They need `pandas` and `pyarrow`. Use the log API until a report needs more.

## Code to delete

- The `--runtime` mode and the `grade.py` file in each case. The check engine replaces them.
- The separate grader process, and the copy of the grader from the case revision. Checks run from the current checkout.
- The single pass or fail result and its exit-code conversion in `runner/inspect.py`.
- Trial facts in `provenance.json` that the Inspect log can hold, such as the agent version, tokens, and duration.

Delete each part in the change that replaces it.

## Evidence

Tests with Inspect `0.3.295` and fake agents, 2026-12-24:

- Three samples with three epochs gave nine separate trials.
- With `retry_on_error=1`, a trial that failed one time ran again and passed. A trial that always failed was recorded as an error and did not change the scores.
- One scorer gave a separate result and reducer for each check.
- A custom sandbox started one guest for each trial, received the sample files, and ran its cleanup after a pass and after an error.

These tests did not start a real guest or a real agent.

## Consequences

- `dotfiles-g7l.7` (repeats and runner errors) needs only settings and a rule for runner errors.
- `dotfiles-g7l.19` (guests) starts with an Inspect sandbox extension, not a custom launcher.
- Each trial must have its own workspace, because repeats can run at the same time.
- Inspect stays a required dependency for trials. The check engine must not import it, so a checker can run without it.
