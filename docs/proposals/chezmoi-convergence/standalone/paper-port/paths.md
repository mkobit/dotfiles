---
title: Home and destination
status: draft
questions: [Q01]
---

# Home and destination

```python
place(
    name = "zellij-config",
    source = "config/zellij/config.kdl",
    dest = ".config/zellij/config.kdl",
)
```

A plain source string is relative to the rule's declaring module.
A plain destination string is relative to the selected deployment root.
The normal default for that root is the user's home.
In a fixture, `dest` points into the fixture while the actual home is a separate input.
Use distinct named values, such as `paths.destination` and `paths.home`, when an input or template needs either value.
Installed config should usually refer to a path relative to home when the consumer supports it. It should not embed a scratch path by accident.

Leave writes outside the selected root out of the short form.
If the complete port needs them, use named deployment roots with explicit bindings and show each binding in the plan.
A fixture must never reach the real home because a rule bypassed the selected root.
Reject absolute target paths and paths that escape their root through traversal or a symlink.
The [chezmoi authoring guidance](https://github.com/mkobit/dotfiles/blob/83e12a8372a86fc557c67e0141b1547365e7407f/src/chezmoi/AGENTS.md) already distinguishes destination and home.
