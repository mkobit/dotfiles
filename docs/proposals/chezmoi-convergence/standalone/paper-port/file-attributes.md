---
title: "File attributes and ownership"
status: draft
questions: [Q01, Q02, Q11, Q15, Q16]
---

# File attributes and ownership

Chezmoi uses [source state attributes](https://www.chezmoi.io/reference/source-state-attributes/) to describe a file's name, kind, permissions, or behavior. In this example, names remain ordinary paths. The `place` rule states the desired kind and metadata. Ownership determines what the tool may change.

## Trial declarations

```starlark
place(
    name="editor-settings-dir",
    dest=".config/example-editor",
    kind="directory",
    mode="0700",
)
place(
    name="editor-initial-settings",
    source="editor/settings.toml",
    dest=".config/example-editor/settings.toml",
    mode="0600",
    policy="create_if_missing",
)
place(
    name="editor-command",
    dest=".local/bin/example-editor",
    kind="symlink",
    target="example-editor-v2",
)
place(
    name="editor-marker",
    dest=".config/example-editor/enabled",
    source="editor/empty-marker",
    mode="0444",
)
```

The marker source contains zero bytes. The symlink target is relative to the link's parent in this trial. The directory declaration describes the directory entry. It claims no children for pruning; see [exact directories](exact-directories.md).

## Paper journey

| What the operator sees or does | What the plan must explain |
| --- | --- |
| Start with a blank destination and inspect the preview. | Show an explicit directory, a seeded private file, a relative symlink, and a read-only empty regular file. Show the declared modes separately from content changes. |
| Modify the seeded settings and remove the marker. | Keep the settings content. Recreate the explicit zero-byte marker. Decide separately whether the create-only policy can restore the settings mode or recreate a file the user deletes. |
| Replace the symlink rule with a regular executable. | Show the type change explicitly. Compare an unchanged owned symlink with an unmanaged or locally retargeted symlink. Replacing the link must not write through it. |
| A parent component under the destination points outside it. | Do not traverse it implicitly. Report the path and distinguish that case from an explicit symbolic link output. |
| Use a platform that cannot reproduce a declared mode. | Report the unsupported requirement. Do not report a permission match that the platform cannot verify. |
| Stop managing the marker, request its removal, or omit it from this apply. | Show the distinct effects on live bytes and ownership. Empty content alone must not imply removal. |

Compare explicit mode strings with named policies such as private, executable, and read-only. Test metadata precedence for individual files and tree placements before choosing defaults, and keep the permission contract separate from encryption and secret resolution.
