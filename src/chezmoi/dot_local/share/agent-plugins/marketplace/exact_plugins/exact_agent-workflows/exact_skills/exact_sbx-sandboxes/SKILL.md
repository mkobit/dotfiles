---
name: sbx-sandboxes
description: Inspect or troubleshoot Docker Sandboxes, or configure a repository-owned SBX environment.
---

# SBX sandboxes

Use host `sbx` for sandbox operations. The `docker` CLI cannot manage these sandboxes.
Inside a guest, run repository commands directly. The guest does not need `sbx`.
Use [SBX orchestrator](../sbx-orchestrator/SKILL.md) for delegated coding and [recovery](../sbx-orchestrator/references/recovery.md) before resuming or replacing a writer.

Read [permissions](references/permissions.md) before requesting an approval, and [authentication](references/authentication.md) before treating a restricted service as logged out.
Use [CLI automation](references/cli-automation.md) for lifecycle commands and tool quirks.
For project changes, use [repository setup](references/repository-setup.md), [environment files](references/environment-files.md), and [repository bootstrap](../repo-bootstrap/SKILL.md).
For a harness change or AGY setup, read [agents](references/agents.md) and [upstream pins](references/upstream-pins.md).
See the [locked sandbox requirements](https://github.com/mkobit/dotfiles/blob/main/docs/designs/openshell-setup.md#locked-sandbox-requirements-openshell--sbx) for shared isolation, egress, autonomy, guest signing, and fast tool/plugin ingestion requirements.
