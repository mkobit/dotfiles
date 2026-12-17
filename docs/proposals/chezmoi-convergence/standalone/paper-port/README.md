# Paper port of a base and synthetic overlay

**Status:** Design exercise. The examples describe proposed behavior. No evaluator or host operation ran.

This revision tests whether three resource types are enough: `place`, `edit`, and `action`.
See [open questions](../questions/README.md) and the [decision log](../decisions/README.md) for the status of each choice.
Keep standard Starlark syntax. Define the execution model in the planner and executor.

The reference base uses `modify_` entries, file trees, external sources, removal lists, and lifecycle scripts.
The [authoring reference](https://github.com/mkobit/dotfiles/blob/83e12a8372a86fc557c67e0141b1547365e7407f/docs/chezmoi-authoring.md) explains why some current edits use structured data and others use text markers.
The overlay below is synthetic. Its hosts, artifact sources, and package names are examples.
These examples test a standalone library design. They do not propose importing or moving an existing chezmoi deployment.

## Base declarations

```starlark
place(
    name="zellij-config",
    dest=".config/zellij/config.kdl",
    source="config/zellij/config.kdl",
    mode="0644",
)

place(
    name="watchexec",
    dest=".local/bin/watchexec",
    source=external("watchexec", member="watchexec"),
    mode="0755",
)

edit(
    name="terminal-shell",
    dest=".zshrc",
    change=text_block("dotfiles.shell", source="shell/zsh-init.zsh"),
    on_missing="create",
)

edit(
    name="agent-settings",
    dest=".config/example-agent/config.toml",
    change=fields("toml", set={("ui", "compact"): True}),
    on_missing="create",
)

place(
    name="editor-plugin",
    dest=".local/share/example-editor/plugins/common",
    source=tree("plugins/common"),
)

action(
    name="editor-plugin-registration",
    provider="example-editor.plugin",
    requires=["editor-plugin"],
    inputs={"package": output("editor-plugin")},
)
```

See [file attributes](file-attributes.md) for kind, mode, and creation policies, and [action dependencies](action-graph.md) for how placements, edits, and actions are ordered.

A source path is a string. Use `tree`, `rendered`, and `external` only when the input needs extra information. They do not create a resource or run work.
`text_block`, exact text replacement, and structured edits describe changes to parts of a file. An `edit` combines the change with a destination snapshot to produce a candidate file and ownership changes. See [inputs and outputs](shared-file-edits.md#inputs-and-outputs).
Use `action` for effects outside the file planner, such as registration and package installation.
An action without a known provider can be an explicit task while we design its contract. It must not gain automatic retry or deletion by default.

## Synthetic overlay

```starlark
mirror(base.artifact("watchexec"), source="example-release-mirror")

# Add a separate key. Do not replace the base edit or copy its settings.
edit(
    name="agent-team-setting",
    dest=".config/example-agent/config.toml",
    change=fields("toml", set={("agent", "profile"): "example-team"}),
    on_missing="create",
)

# Narrow the base selection and add one host-specific package.
override(
    base.resource("editor-plugin"),
    source=tree(base.source("plugins/common"), exclude=["experimental/**"]),
)
place(
    name="editor-team-plugin",
    dest=".local/share/example-editor/plugins/team",
    source=tree("plugins/team"),
    when=host.profile.equals("workstation"),
)
```

An overlay names the base resource or artifact it changes. A misspelling or a missing base declaration stops planning.
Files from both layers can contribute to a target tree without copying a base checkout into an assembled source tree.
Labels such as `base.source` keep a path attached to its source layer. They do not depend on which file evaluates the rule.
The plan records the target, owning rule, source layer, and reason for each selection.
A mirror changes where a pinned artifact comes from. It cannot change the digest.
The [composition profile](execution-selection.md) selects the binary independently of its pin and platform support.

## What would happen

| Input | Proposed plan |
| --- | --- |
| Base only, supported platform | Place the release from its pinned source. Add the base setting and shell block. Place and register the base plugin. |
| Overlay on a workstation | Use the mirror for the same pin. Add both settings in one edit transaction. Exclude the inherited experimental files and place the team package. |
| Overlay on a restricted profile | Skip the release and the team package. Keep independently owned copies. Report any prior outputs that need explicit retirement. |
| Overlay selects the install on a supported platform with no lock pin | Report the selecting rule and the missing pin. Do not apply. |
| Base revision lacks Watchexec | Reject the unresolved overlay references. Do not treat them as a host exclusion. |
| Overlay is removed | Restore base selection. Report the former overlay resources that need explicit retirement or transfer. Do not guess from an unavailable overlay checkout. |

The examples model the [Watchexec pin mismatch](artifact-selection.md) and the [overlay selection cases](https://github.com/mkobit/dotfiles/blob/83e12a8372a86fc557c67e0141b1547365e7407f/docs/proposals/chezmoi-convergence/topics/overlay-data-and-plugins.md).
They illustrate behavior and do not reproduce all host rules.

See [shared file edits](shared-file-edits.md) for the ownership, retry, and formatting cases.

## Map the other current cases

| Current family | Proposed representation | Remaining design question |
| --- | --- | --- |
| Normal, private, and executable files; links; directories | `place` with explicit type, mode, and target | How do links, exact directories, and platform permissions differ? |
| Templates, downloaded archives, fonts, and plugin files | `place` with typed source and optional selection | Which formats need a renderer? When can directory contents be known before fetching? |
| Ignore rules, deselection, and removal lists | Selection, explicit retirement, and ownership records | How do we adopt or retire existing files that have no new ownership record? |
| CLI installs, plugin registration, and browser or OS integration | `action` providers or explicit setup tasks | Which actions have reliable read, change, retry, and removal methods? Which should leave the deployment tool? |
| Before, after, once, and on-change scripts | Action dependencies, explicit one-time operations, or actions keyed by declared inputs | What must stop before a file changes? What must restart even when a change fails? Which script triggers were accidental? |
| Base installs and scripts on overlay hosts | Select named resources in one composition profile | Which base resources can an overlay inherit by default? See [execution selection](execution-selection.md). |
| Host detection and credentials | Declared host facts and secret references | How are unknown facts resolved? Which attributes can appear in a plan? |
| Evals, tests, and docs next to deployed files | Explicit package selection | Can the eval runner stage the same runtime files that deployment selects? See [source layout and package selection](source-layout.md). |
| Inspect or test generated files before apply | Render a selected package to a separate directory | Which inputs identify those bytes? See [render before apply](render-before-apply.md). |

The next paper review should trace three cases all the way through: a mirrored release, an inherited plugin with a narrow exclusion, and a live edit with another writer.
Record the expected plan and ownership after each transition.
Then classify the other current entries as preserved, changed, or retired before deciding that the rule set covers the full replacement.
See the [standalone scope](../README.md) and the [execution environments](../environments.md).

See [language alternatives](language-alternatives.md) for the syntax comparison.
