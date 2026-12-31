---
title: Execution environments
status: draft
questions: [Q09, Q17, Q18, Q24]
---

# Execution environments

Design the Rust library so a caller can resolve rules and render a package without access to a live home directory.
The portable part takes explicit source files, facts, input values, pins, and any snapshots that edits need.
It returns a plan and generated files or explains which inputs are missing.
Keep host operations behind interfaces. A caller provides only the operations its environment permits.

| Environment | First case to design | What remains open |
| --- | --- | --- |
| Gemini Web | Supply source and input files and retrieve the rendered package or plan. | Confirm what can execute and which artifacts can enter or leave that workflow. Consider an integration that invokes the Rust library elsewhere if the web host cannot run it. |
| Sandbox | Render and apply to a disposable root. Run only the selected actions that the sandbox supports. | Decide how to supply host facts, cached artifacts, and credentials. Show what is unavailable. |
| Real development machine | Inspect a plan, apply selected changes, and retry a failed action. | Define filesystem access, ownership records, process execution, permissions, and recovery. |

Use the same rules and inputs to generate a templated skill in each environment.
When the inputs and supported file features match, the rendered package must match.
Apply is a separate operation. The same plan can contain an action a host cannot perform.
Report that action as unsupported with its reason. Do not report a full apply as successful.
If a plan requires an unobserved live file, request a snapshot or report the edit as unresolved.

Do not choose Wasm, a hosted service, or a native wrapper for Gemini Web before checking its capabilities.
Do not make the native CLI the only interface to the library.

## Paper case: one package across three environments

The case applies [D06: Render before apply and evaluation](decisions/d06.md) and [D07: Support distinct execution environments](decisions/d07.md).
It uses a synthetic skill. No runtime or host operation ran for this case.

All three callers supply the same source revision, overlay selection, profile, facts, and input values.
The fixture uses the `workstation` profile and sets `topic` to `deploy`.
The template at `skills/example/SKILL.md.tmpl` renders these UTF-8 bytes, with LF after each line:

```markdown
---
name: example
description: Explain deploy.
---

Explain deploy.
```

The placement `example-skill` selects that template from the base layer.
It produces `SKILL.md` with mode `0644` in the package and maps it to the logical target `.local/share/example-agent/skills/example/SKILL.md`.
The profile also selects the dependent action `register-example-skill`, which requires a registration provider.
This fixture has no secrets, external artifacts, or edits that read live files.

### Compare the results

The draft comparison has three parts:

| Result | What the case compares |
| --- | --- |
| Portable plan | The selected placement, target, source, owning rule, and dependency edge to the registration action match. |
| Rendered package | The relative file path, file type, and bytes match. The package manifest also records the planned mode separately from any staging transport. |
| Host result | The capability checks and operation results can differ. These results stay separate from the portable plan and the package identity. |

An eval takes only the rendered package as the skill input. Its case files and the render manifest stay outside the package.
A later apply can use the same rendered package or verify that it plans to deploy an equivalent package.
A different staging root, ZIP timestamp, or registration result does not change the package that the eval tested.
If a caller changes `topic`, the bytes change and the prior eval no longer applies.
If a caller omits `topic`, the package is unresolved and the caller gets no partial package to evaluate.

| Environment | Expected result with the fixture |
| --- | --- |
| Gemini Web | A render integration would return the portable plan and package from the supplied inputs. The fixture adapter has no live apply operations: placement and registration are unsupported for apply. |
| Sandbox | The adapter stages the package and can apply it under a disposable root. The fixture adapter has no registration provider. An apply request that includes registration must report it as unsupported. |
| Development machine | The adapter can apply the placement to the configured destination and then call the registration provider if permission and prerequisites allow. A provider failure identifies the failed action and the placement already made. |

A full apply with a known unsupported operation reports that limit before it changes files.
The sandbox can still stage the package and may apply an explicit selection limited to the placement.
Staging alone records no live placement or registration success.
See [action dependencies](paper-port/action-graph.md) for selection and failure behavior.

Target lookup starts at the logical target and returns `example-skill`, the base template path, and the selected profile.
Source lookup starts at the template and returns the same target and owning rule.
The dependent action remains visible on every plan. A missing provider explains why it cannot run on that host.

### Check the web integration

[Gemini Apps Help](https://support.google.com/gemini/answer/14903178) documents file, code folder, and GitHub repository inputs.
That documents ways to supply files to Gemini Web. It does not establish that Gemini Web can run the renderer or return the package byte for byte.
A capability check must show how to supply the fixture, call the same renderer, and retrieve the plan and package for comparison.
Until that check runs, the Gemini Web result is unverified. A generated text answer does not count as a render result.
The choice between a browser runtime and a renderer that runs elsewhere stays open in [Q18](questions/q18.md).

## Paper case: a guest image

An image build is a deployment with no user, no services, and no later apply.
The [shared guest image](https://github.com/mkobit/dotfiles/blob/b7985d1631079cfd34259fa1b4534d3667a9f757/src/openshell/images/shared/Dockerfile), deleted on 2026-12-30, showed what the current stack does:

| Observation | Requirement to consider |
| --- | --- |
| One `chezmoi apply` writes downloaded CLIs, mise tools, and rendered skills into one image layer of about 2 GB. The builder keeps the downloads, but a change to any source file writes the full layer again. | Group outputs by how often they change, so that a build can apply pinned downloads and rendered files in separate steps. |
| The guest configuration turns off most host packages and tools one at a time. A new host tool is on in the guest until someone turns it off. | Let a profile start empty and select what the guest needs. |
| The image is built for `/sandbox`, which is read-only in the guest. The guest uses a different, writable home directory, so mise did not find its installed tools and downloaded them again. | Keep the location of installed tools separate from the home directory, and tell each consumer where they are. |
| The guest network rules name the path of each program. When `uv` ran from the image and not from the home directory, its downloads were refused. | Report the final path of each executable in the plan, because other policies depend on it. |

On 2026-12-28, one environment variable that points mise to the tools in the image reduced `mise install` from 13 seconds to less than 1 second.
Thus the last two rows do not need a new tool. The first two rows are also possible with chezmoi: select targets for each step, and change the defaults.
Use this case to compare the designs, not as a reason to replace chezmoi.

The question stays open in [Q24](questions/q24.md).

## Sync skills to Gemini Web

Use a Gemini overlay like the work overlay. It selects skill files from the base,
adds Gemini-specific instructions, and owns the Gemini skills it generates.
Keep its inputs in a private overlay when they contain personal instructions.
Use the [Gemini Web manifest](../../../../src/chezmoi/.chezmoidata/ai/gemini_web.toml)
for the weekly sync's public skill selection.
The manifest pairs Gemini skill names with their sources and lists the references
to refresh within the overlay's existing Obsidian skill.

### Select and resolve the package

The overlay profile selects a named output and its variant. The environment
reports which operations it can perform. For example, a workstation can stage
inputs for a Gemini Web output, and Gemini Web can perform the live sync. Keep
the selection in the profile so shared rules need no Gemini-specific enable
flags. See [execution selection](paper-port/execution-selection.md).

A variant can render a single `SKILL.md`, move detail into linked reference
files, or generate plugin metadata. Resolve the requested variant through
its dependencies. Use the Buck2 model for discovery: when a declared step
produces a manifest, its contents can determine the files and work needed to
finish that package. The preview shows pending inputs and fills in the file
list as they resolve. Evaluate the resolved package for each variant. Wait
for a complete selection and successful staging before disabling any live
outputs. See [Buck2 dynamic dependencies](https://buck2.build/docs/rule_authors/dynamic_dependencies/)
and [the v3 discovery case](paper-port/dynamic-dependencies.md).

### Paper case: shared sources, different packages

The [AI content compiler](../../../../docs/designs/ai-content-lifecycle.md#build)
already builds separate local packages from shared inputs. This case extends
that design to a web export that can select skills across plugin boundaries.
Use the same resolved set of authored and pinned upstream skills as input to
both the local plugin variants and the Gemini Web variant. Each variant can
select exact skill paths and use shared render steps, such as excluding
host-only metadata or copying a reference tree with its directory structure.
The Gemini Web export has its own selection, separate from local `hosts` lists.

Compare these package layouts with fictional inputs:

| Layout | What the render produces |
| --- | --- |
| Local plugins | Keep skill and plugin boundaries. Generate the metadata each local host needs. |
| Bundle of skills | Put several complete skill directories in one export. Each keeps its own `SKILL.md` and references. |
| One skill with references | Use one entry `SKILL.md` to route each request to a reference. Refresh selected reference subtrees while the overlay owns the wrapper. |

A bundle gives the selected skills one delivery unit. A single entry skill
changes how the agent finds and uses instructions, so it needs its own eval.
Use the Obsidian reference refresh as a case for the wrapper layout. The overlay
selects which reference subtrees to refresh and where each subtree goes.

The preview should record each output path, its source revision, and the render
steps that produced it. Compare repeated renders for the same inputs, check
for file conflicts and broken links, and compare local builds with and without
the web export selected. Use the [rendered package for evaluation](paper-port/render-before-apply.md).
The choice of web package layout stays open until a live trial shows which
files Gemini Web accepts and how the agent uses them. See [Q18](questions/q18.md).

### Run the sync

From the composed source, stage the sync list, overlay instructions, and selected
skill files in a fresh temporary directory. Stage any shell helpers as files.
In this example, `composed_source` names the composed source directory,
`stage` names the temporary destination, and `stage_config` supplies the overlay's
staging configuration. Use a private scratch directory for `stage_state`.

```sh
chezmoi --source "$composed_source" --destination "$stage" \
  --config "$stage_config" --cache "$stage_state/cache" \
  --persistent-state "$stage_state/chezmoistate.boltdb" \
  apply --exclude=scripts,externals --parent-dirs \
  "$stage/gemini-sync.txt" "$stage/gemini-instructions.md" \
  "$stage/skills/example/SKILL.md" "$stage/skills/example/scripts/check.sh"
```

Pass each selected file as a target. The example excludes chezmoi script and
external entries. [Chezmoi apply flags](https://www.chezmoi.io/reference/commands/apply/) ·
[Entry types](https://www.chezmoi.io/reference/command-line-flags/common/#available-entry-types)

After staging succeeds, have Gemini read the list and regenerate the selected
skills with the overlay instructions. Use the
[write-agent-context skill][write-agent-context]
to review the generated instructions.

Give Gemini the record from the last successful sync. For each selected source,
reuse its recorded output when that output still belongs to the overlay. Let
Gemini resolve naming conflicts while preserving existing Gemini-authored
skills. Disable an overlay output when the new list drops its source. Never
overwrite, disable, or delete a skill that exists only in Gemini Web, such as
`budgeting`, even if a dropped source had similar content. After sync succeeds,
record each source with the output name Gemini actually used.

The staging command was checked with synthetic inputs. Live Gemini regeneration
and disabling still need a trial. Use a disposable skill to check an update
and then remove it from the list. If the skill calls a shell helper, run the
helper with fictional inputs in the intended environment.

[write-agent-context]: ../../../../src/chezmoi/dot_local/share/dotfiles-ai/exact_authored/exact_dotfiles/exact_agent-workflows/exact_skills/exact_write-agent-context/SKILL.md
