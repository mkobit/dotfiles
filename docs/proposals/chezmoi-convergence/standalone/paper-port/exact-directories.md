---
title: Exact directories
status: draft
questions: [Q02]
---

# Exact directories

Try one field on the same `place` rule rather than a separate exact rule:

```python
place(
    name = "editor-plugins",
    source = tree("plugins"),
    dest = ".local/share/example-editor/plugins",
    prune = "all",
    keep = ["local/**"],
)
```

| Live entry absent from the desired tree | Default: prune previously managed entries | Exact: `prune = "all"` |
| --- | --- | --- |
| Unchanged file installed by the rule | Remove it. | Remove it. |
| Untracked file outside `keep` | Leave it alone. | List it as an unmanaged removal in the plan. |
| File under `local/**` | Preserve it. | Preserve it. |
| File claimed by another rule | Resolve or reject the overlapping claim. | Reject the overlap before planning any deletion. |
| Locally changed file that the tool installed | Report a conflict. | Report a conflict. |

A source filter controls what enters the desired tree. `keep` protects live content. Excluding a source file is not an instruction to preserve its live copy.
Decide exactness after combining the authorized base and overlay contributions to the one tree. Do not prune from an incomplete directory listing or before external members are known.
For example, the base may supply `common/SKILL.md` and the overlay may add `team/SKILL.md`.
Both belong to the desired tree. An old `retired/SKILL.md` appears in the removal list, while `local/notes.md` stays.
If a source also claims a path under `local/**`, report the overlap instead of guessing which instruction wins.
Before the first exact apply to an existing directory, show the complete unmanaged removal set and require explicit adoption of that boundary.
The main UX test is whether the reader can predict which files survive without knowing filename prefixes or internal state names.
Compare this behavior with [chezmoi exact directories](https://www.chezmoi.io/reference/target-types/).
