# Mise writing selection evals

These cases show if an agent loads `mise-writing` when a request does not name it. See [Run a skill eval](../../../../../../../../../../../../docs/evals/run-skill-eval.md) to run them.

The checks cover the result of the task. They do not decide selection. Read `skill_read` in the [trial record](../../../../../../../../../../../../docs/evals/run-skill-eval.md#trial-record) for that:

| Case type | `skill_read` | Meaning |
| --- | --- | --- |
| Select | `true` | Correct selection |
| Select | `false` or `null` | Inconclusive. Look for a read in the event stream that the runner did not find. |
| Near miss | `true` | Wrong selection |
| Near miss | `false` or `null` | No wrong selection was seen. This alone does not prove that the skill did not load. |

A runner error is always inconclusive. Use repeated trials, because selection can change between trials.

| Case | Type | Set | Staged alternatives | Skill that fits better | Failure that it can show |
| --- | --- | --- | --- | --- | --- |
| [Pin Node](pin-node/case.toml) | Select | Development | `command-line-automation`, `black-box-testing` | None | The skill does not load for a tool version. |
| [Rerun on save](rerun-on-save/case.toml) | Select | Development | `command-line-automation` | None | The skill does not load for watch mode. |
| [Local override](held-back-local-override/case.toml) | Select | Held back | `command-line-automation` | None | The skill does not load for an environment overlay. |
| [Java record](near-miss-java-record/case.toml) | Near miss | Development | `java-writing` | `java-writing` | The skill loads because the project has a Mise config. |
| [Workflow timeout](near-miss-workflow-timeout/case.toml) | Near miss | Development | `command-line-automation`, `black-box-testing` | None | The skill loads because a workflow runs Mise. |
| [Makefile target](held-back-near-miss-makefile/case.toml) | Near miss | Held back | `command-line-automation` | None | The skill loads for a different task runner. |

Use the development set when you change the skill description. Run the held-back set only to check the final description. If you change the description because of a held-back result, move that case to the development set and write a new one.

A case stages only the skill under test and its `alternatives`. Each selection and near-miss case stages at least one plausible alternative skill, so `skills_loaded` in the trial record can show which staged skill loaded. An empty `skills_loaded` is inconclusive.
