---
name: java-writing
description: Write or modernize core Java for JDK 17 and later. Use for records, sealed types, pattern matching, virtual threads, streams and Gatherers, sequenced collections, or value types with existing Guava or AutoValue dependencies.
---

# Java writing

Check the project's target release (for example, `--release` in the build) before selecting an API or language feature.
Use stable features for that release by default.
Check the exact target release and its preview settings before using a preview API. Its signature can change between releases.
Keep existing code when a newer feature does not improve the requested change.

| Task | Feature and first stable JDK | Reference |
|---|---|---|
| Filter or transform data | Streams (8); stream Gatherers for stateful or windowed operations (24) | [Streams and Gatherers](references/streams-and-gatherers.md) |
| Model variants or match types | Pattern matching for `instanceof` (16); sealed types (17); pattern matching for `switch` and record patterns (21) | [Pattern matching and records](references/pattern-matching-and-records.md) |
| Model value types | Records (16); Guava `Immutable*` or `@AutoValue` if the project already uses the relevant dependency | [Immutability and value types](references/immutability-and-value-types.md) |
| Run concurrent tasks | Virtual threads (21); scoped values (25); structured concurrency (still preview in 25) | [Virtual threads and structured concurrency](references/virtual-threads-and-structured-concurrency.md) |
| Access the first or last item, or reverse encounter order | `SequencedCollection` or `SequencedMap` (21) | [Sequenced collections](references/sequenced-collections.md) |

See [JDK milestones](references/jdk-milestones.md) for the status at JDK 17, 21, and 25.
String templates were withdrawn after JDK 22 and never became stable.
