---
title: Inputs and init
status: draft
questions: [Q03]
---

# Inputs and init

Try a small TOML stack. Borrow explicit profiles from [Bazel rc files](https://bazel.build/run/bazelrc) and visible local overrides from [mise configuration](https://mise.jdx.dev/configuration.html).
Do not use the current directory to discover arbitrary config files.

```toml
# Machine config at an explicit path, outside the managed destination.
profile = "workstation"

[roots]
destination = "/example/fixture-home"

[inputs]
editor_compact = true
release_source = "example-mirror"
```

1. Load the schema and repository defaults for the selected base and overlays.
2. Read the profile name from the explicit invocation or machine config. Load that profile's values.
3. Apply machine config values, then explicit invocation overrides. Report the origin of each effective value.
4. Validate required values, types, and unknown keys before planning.

Replace a scalar or list as a unit. Merge a map only if its schema declares keyed merge behavior. Keep overlay rule changes separate from input precedence.
Precedence comes from the layer, never from a file name. Report each value that lost, because chezmoi [drops it without a message](../../topics/overlay-data-and-plugins.md#evidence-and-cases).
Keep detected facts, user inputs, and secrets distinct. A fixture supplies declared test facts through its own input file.
Use secret references in the stack. Resolve secret values where required and keep them out of the plan.
A missing input remains unresolved. It must not turn into an implicit prompt or a different host profile.
An optional setup command could write a machine config. Planning should consume the config directly, without a generated init file that can fall out of date.

See [catalog tool variants](catalog-tool-variants.md) for a case that separates profile and platform settings from arguments to a check.
