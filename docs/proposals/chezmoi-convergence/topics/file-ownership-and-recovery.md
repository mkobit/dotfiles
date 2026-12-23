# File ownership and recovery

A missing file can mean a host never selected it, an update removed it, or an earlier action failed.
The design needs to distinguish the intended result from the result that the host reports.

## Evidence and case

AI content once needed a staged removal: mark a skill absent, apply on each host, and then delete its catalog entry.
Now, deleting the entry is sufficient. The next apply compares the declarations with each host and removes the rest.

[#1487](https://github.com/mkobit/dotfiles/pull/1487), [#1489](https://github.com/mkobit/dotfiles/pull/1489), and [#1490](https://github.com/mkobit/dotfiles/pull/1490) deleted lock files, swap recovery, and a separate verify command for cases that the next apply repairs.
In #1490, the non-test Python went from 3,282 to 1,855 lines. The [installer rules](../../../../src/python/ai_content/README.md#install) show what still needs a record:

- **Items that the host does not list:** Codex does not list a plugin after its marketplace loses it, so apply must remember what it installed.
- **Copies that the host owns:** apply compares a recorded digest with the new content. It does not find an edit in the copy that Codex or Antigravity made.
- **Shared folders:** apply removes only the skill and agent folders that it recorded, so folders with other names stay.

The cost is that an undeclared Claude Code or Codex plugin is removed, also one that a person added.

The [Python CLI installer](../../../../src/chezmoi/.chezmoiscripts/run_onchange_after_08_install-local-bin-tools.sh.tmpl) suppresses uninstall errors, so script completion alone does not prove that a command is absent.

Use a removal case with one managed file and one unrelated file. Include an interrupted attempt and a later retry.
Distinguish pending removal, failed or skipped work, and confirmed absence.

## Open questions

- What must the current owner retain so it can remove a previously selected item on a later run?
- What should happen when a local edit and a new desired version disagree?
- Which failure can the current owner not handle through better triggers, retry, or verification?
- If a later design changes the owner, how will it prevent two writers and preserve recovery after interruption?
