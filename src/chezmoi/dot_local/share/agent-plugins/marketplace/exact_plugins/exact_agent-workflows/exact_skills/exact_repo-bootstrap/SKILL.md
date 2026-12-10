---
name: repo-bootstrap
description: Prepare a repository for a native SBX task and verify that the guest is ready before task work starts.
---

# Repository bootstrap

Accept the same assignment from a person or an agent.
Record the task scope and exclusions, branch and base commit, required checks, action authority, and return location.
The default permits edits and checks; the host retains delivery, signing, and tracker changes.
An explicit private clone assignment can grant specific additional actions.

Follow [repository setup](../sbx-sandboxes/references/repository-setup.md) to create or reuse the guest with the repository's tracked SBX environment and kit.
Before work starts, verify that the guest matches the assignment and can run the project checks with the required tools, trusted configuration, and frozen dependencies.
If the kit leaves the guest unready, repair the kit within the assigned scope or report the setup defect and stop.
Do not run manual tool or dependency setup to bypass a kit defect.
