# Assigned guest delivery

Use this procedure only when the assignment explicitly grants tracker, signing, remote writes, PR, and merge authority.
The project supplies the tracker and sync procedure, remote, and dedicated signing subkey. Stop when any required input or authorization is missing. Never substitute a normal signing key.

Use the [tracker procedure](../../sbx-orchestrator/references/tracker.md) to claim and verify one eligible issue.
Use one implementation writer and a separate reviewer. Repair only within the assigned scope.
Sign commits with the assigned GPG subkey and verify each signature before pushing the assigned branch to the required remote.

Reuse an existing PR for the branch and unit. Derive applicable CI jobs from the workflow and repository requirements.
An empty required-check result from `gh pr checks` does not prove workflow success. Missing, pending, failed, cancelled, stale, or skipped required results block merge.
After any new commit, verify its signature and the checks for the new head. Use squash merge with matching-head protection only if the assignment and repository permit it.

Verify the merge before tracker closure and read back the synced closed state. Return the issue, PR, verified head, check results, and logs.
After interruption, use [recovery](../../sbx-orchestrator/references/recovery.md) before repeating an external action.
