---
title: Language choices
status: draft
questions: [Q07]
---

# Language choices

[Standard Starlark grammar](../decisions/d01.md) is the accepted basis. The project defines its own built-ins and execution model. The [Starlark specification](https://github.com/bazelbuild/starlark/blob/master/spec.md) describes deterministic evaluation and host-defined built-ins.

The remaining choice is how much computation to allow. A plain declaration keeps ownership and source location visible. A pure helper can reduce repetition when one source tree produces several packages. A helper that generates rules must preserve each rule's stable name and show where the call came from.

Use the same plugin case to compare plain declarations with a helper. Typed TOML can serve as a data-only comparison. [CUE unification](https://cuelang.org/docs/tour/basics/unification/) is a reference for combining constraints. Neither comparison changes the accepted grammar.
