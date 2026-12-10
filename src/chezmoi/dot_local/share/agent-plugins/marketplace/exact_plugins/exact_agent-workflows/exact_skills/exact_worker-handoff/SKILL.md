---
name: worker-handoff
description: Start or return a Docker Sandbox assignment, including an authorized tracker queue task.
---

# Worker handoff

Use the [assignment contract](references/assignment.md) before acting. Check guest readiness with [repository bootstrap](../repo-bootstrap/SKILL.md).
Use [architect scoping](../architect-scoping/SKILL.md) for the assigned unit.

For an authorized queue task, use the project's native tracker procedure. For a Beads replica, use the [replica procedure](../sbx-orchestrator/references/tracker.md).
Follow [guest delivery](references/delivery.md) only when the assignment grants it. Otherwise return changes and check results to the host.
