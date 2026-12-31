# Sequenced collections

[JEP 431](https://openjdk.org/jeps/431) added `SequencedCollection`, `SequencedSet`, and `SequencedMap` in JDK 21.
When replacing index access with `getFirst()` or `getLast()`, preserve the caller's contract for empty collections.
`reversed()` returns a view of the original collection. Copy it if callers need a separate collection.
