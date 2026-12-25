# OpenShell sandbox skill evals

There are no cases for this skill now.

The case `no-git-bundle-handoff` was retired on 2026-12-25. It asked how a guest returns its result to the host, and used regexes to grade the answer.

| Trial, 2026-12-20 | Result | What the regexes measured |
| --- | --- | --- |
| Original guidance | 0 of 8 checks passed | The answer recommended a `git bundle` transfer. This was a real failure. |
| Two versions of the new guidance | 7 of 8 checks passed | The answer only said not to use a bundle. This was a false failure. |
| New guidance, neutral directory names | 8 of 8 checks passed | The answer used the words of the skill. |

A regex cannot tell a warning from a recommendation, and it rewards the wording of the skill.
A replacement must check behavior: record the commands that the agent runs in the guest, and include a near miss where the user gives a return path.
