---
title: Shared file edits
status: draft
questions: [Q05, Q20]
decisions: [D09]
---

# Shared file edits

A shared file needs a different contract from a file that `place` owns.
The current [Codex edit](https://github.com/mkobit/dotfiles/blob/83e12a8372a86fc557c67e0141b1547365e7407f/src/chezmoi/dot_codex/modify_private_config.toml) reads live TOML. It keeps the original bytes when managed values already agree.
The [shell edit](https://github.com/mkobit/dotfiles/blob/83e12a8372a86fc557c67e0141b1547365e7407f/src/chezmoi/modify_dot_zshrc.tmpl) replaces a marked block and leaves unrelated shell text in place.
The [Claude edit](https://github.com/mkobit/dotfiles/blob/83e12a8372a86fc557c67e0141b1547365e7407f/src/chezmoi/dot_claude/modify_settings.json) also needs collection operations. A whole-list replacement cannot express its behavior.

| Current pattern | Proposed operation | Design point |
| --- | --- | --- |
| Git and shell include blocks | `text_block(id, source)` | Own the marked span. Reject duplicate or malformed markers. Treat pre-existing foreign markers as unmanaged. |
| Unmarked lines in a plain-text config | `replace_text(before, after, expect)` | Replace only an unambiguous match. Preserve all bytes outside the match. |
| Codex TOML and agent JSON settings | `fields(format, set, unset)` | Own exact key paths. Do not claim parent objects or write unrelated values. Reject overlap with another edit unless they explicitly compose. |
| Permissions, shortcuts, or dictionaries | A list operation with a declared item identity | Add or remove named items. Decide identity, ordering, duplicate policy, and how to handle an existing identical item before allowing removal. |
| App settings that exist only after first launch | `on_missing = "skip"` | Report that the edit needs a file from the app. Avoid silently creating an incomplete file. |
| Behavior that needs a custom transform | A separately named transform with declared inputs and ownership | Use existing behavior as a reference case. Keep custom transforms out of the small rule set until the paper port proves they are necessary. |

## Inputs and outputs

An `edit` describes a transform of a destination file. [D09](../decisions/d09.md) gives plain text and structured data the same input and output contract. An edit can replace a marked block, match an exact span of unmarked text, or change a field in a structured format.

**Inputs:** The declared change, a snapshot of the destination file (bytes and metadata, or a known absence), and available ownership records for the affected keys or text regions. The snapshot can come from a live read or a fixture. If the planner has neither a snapshot nor a known absence, the result is unresolved. `on_missing = "create"` applies only to known absence. An edit that inserts a text block also reads the declared block source.

**Planned output:** Candidate bytes for the complete file, a diff, and the proposed ownership changes for the keys or text regions the rule manages. A conflict produces a diagnostic instead of a write. A no-op preserves the original bytes and can report agreement without claiming ownership. Compatible edits that target one path share one snapshot and produce one candidate file.

**Apply:** After checking that the live file still matches the snapshot, apply can write the candidate and record the agreed ownership changes. Staging can expose the candidate without changing the live file. A `place` derives its desired bytes from source; an `edit` derives its desired bytes from a snapshot and a declared change.

## Plain-text edit

An application uses a line-based configuration format with no parser in the tool. The base needs to replace one existing line and preserve the rest of the file byte for byte.

```starlark
edit(
    name="editor-local-include",
    dest=".config/example-editor/startup",
    change=replace_text(
        before="include legacy.conf\n",
        after="include local.conf\n",
        expect=1,
    ),
    on_missing="error",
)
```

The snapshot contains:

```text
# My startup settings
include legacy.conf
bind F9 build
```

The candidate contains:

```text
# My startup settings
include local.conf
bind F9 build
```

| Snapshot on the next run | Proposed result |
| --- | --- |
| The new line is present once, and the old line is absent. | Report no change. If the new line existed before the rule first ran, report agreement without adopting it. |
| Either line occurs more than once, or both lines are present. | Report an ambiguous match. Do not choose a line or write the file. |
| Neither line is present. | Report a missing match. Do not append a line without an explicit insertion rule. |
| The shortcut changes after preview. | Replan from the new snapshot. Preserve the changed shortcut. |

This example matches exact bytes at full-line boundaries. A line inside a comment or prefixed with other text is not a match. Test insertion and deletion as separate cases. Decide how matches handle line endings, duplicate context, and overlap with another edit. Marked blocks still fit cases where the tool supplies and updates a whole region. For work that neither operation can express, compare a pure transform that takes the snapshot and declared inputs and returns candidate bytes. Its output still needs the same preview and apply checks. Its ownership contract remains open.

## Structured edit

The base can also ask for a TOML key:

```starlark
edit(
    name="agent-settings",
    dest=".config/example-agent/config.toml",
    change=fields("toml", set={("ui", "compact"): True}),
    on_missing="create",
)
```

For example, the captured file contains:

```toml
[ui]
theme = "dark" # My choice
```

The candidate adds the declared key:

```toml
[ui]
theme = "dark" # My choice
compact = true
```

For example, the base and overlay edits in the [base and overlay examples](README.md) can produce this plan:

| Live input | Planned result |
| --- | --- |
| `ui.compact = true` from the last apply | Keep the existing value. |
| `agent.profile` is absent | Add `"example-team"` under the overlay's ownership. |
| `ui.theme = "dark"` with a user comment | Keep the value and comment. Report any formatting change the editor cannot avoid. |
| `ui.compact = false` after a user edit | Report a conflict and leave this file unchanged, including the pending overlay addition. |

## Selection, change, and ownership

[JSON Pointer](https://www.rfc-editor.org/info/rfc6901) identifies a location in a JSON document. [JSONPath](https://www.rfc-editor.org/info/rfc9535) queries for matching nodes and can return zero, one, or many. [JSON Patch](https://www.rfc-editor.org/info/rfc6902) uses pointers for an ordered sequence of changes or tests. Importing a patch does not establish what the deployment owns or make the patch safe to repeat.

Try a common edit contract with selectors appropriate to the format:

| Role | Plain text | Structured data |
| --- | --- | --- |
| Select | Find a unique anchor or marked region. | Resolve an exact field, an item by identity, or a format-specific query. |
| Change | Replace a span or insert at an anchor. | Ensure a value or absence, or apply an explicit sequence of operations to the snapshot. |
| Track ownership | Identify the declared block or explicitly claimed region. | Track the logical field or item identity independently of its current array index. |

Use the same plan and apply contract for each format. The selector reports what matched. The change reports the candidate bytes. Ownership records what the rule may change on a later run.

For example, enable the tool whose `id` is `build` in a JSON `tools` array. A JSONPath query such as `$.tools[?@.id == "build"]` finds the item. In one snapshot, a JSON Patch operation could replace `/tools/0/enabled`. If the app reorders the array, the next plan looks up `build` again and might resolve `/tools/2/enabled`. The rule still concerns the same logical field. If two items claim that ID, report both and stop. If no item matches, decide explicitly whether to skip, fail, or insert an item. A selector does not make that choice.

Use fixed paths or a simple keyed lookup for the common cases in the paper port. Compare those with general queries and imported JSON Patch in [Q20](../questions/q20.md). A patch copied from a diff can be useful for one snapshot; a desired-state rule should be safe to plan again after the file changes. Leave the public syntax open.

Apply these rules to the shared file:

- If all the managed values agree and no edit is necessary, do not write the file. The comment and the file bytes stay intact.
- If only unrelated content changes after preview, invalidate that file's preview. Plan again from the new file and keep the user's change.
- If the user changes managed content, report the last applied content, the live content, and the desired content. Require an explicit resolution.
- If an edit first sees a pre-existing value, distinguish agreement from adoption. An edit must not remove an unclaimed value on retirement.
- If the parser cannot preserve unrelated formatting, report the formatter's effect before writing. Do not promise that a general TOML or JSON serializer can keep comments and layout.
- If the file cannot be parsed, stop that edit and explain why. Do not generate a replacement from an empty object.

Combine compatible edits for one file in a single plan and write. Record its original digest and check it again just before replacement.
Use a temporary file in the same directory for atomic publication where supported. Keep the file metadata required by the contract.
A digest check and an atomic rename do not prevent another application from writing at the same time.
Define how to detect and report that risk for each live writer. Use a lock only when both writers can honor it.
