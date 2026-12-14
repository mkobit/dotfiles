# File ownership and recovery

A missing file can mean a host never selected it, an update removed it, or an earlier action failed.
The design needs to distinguish the intended result from the result that the host reports.

## Evidence and case

The [AI deployment guide](../../../../src/ai/README.md) describes a staged removal: mark a skill absent before removing its catalog entry.
This gives hosts a chance to remove files that an earlier apply installed.
The [Python CLI installer](../../../../src/chezmoi/.chezmoiscripts/run_onchange_after_08_install-local-bin-tools.sh.tmpl) suppresses uninstall errors, so script completion alone does not prove that a command is absent.

Use a removal case with one managed file and one unrelated file. Include an interrupted attempt and a later retry.
Distinguish pending removal, failed or skipped work, and confirmed absence.

## Open questions

- What must the current owner retain so it can remove a previously selected item on a later run?
- What should happen when a local edit and a new desired version disagree?
- Which failure can the current owner not handle through better triggers, retry, or verification?
- If a later design changes the owner, how will it prevent two writers and preserve recovery after interruption?
