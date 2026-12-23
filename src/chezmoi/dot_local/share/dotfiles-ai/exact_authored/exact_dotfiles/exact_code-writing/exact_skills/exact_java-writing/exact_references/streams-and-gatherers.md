# Streams and Gatherers

[JEP 485](https://openjdk.org/jeps/485) made `Stream.gather` stable in JDK 24.
Use `Gatherers.windowSliding` or `windowFixed` for windows and `fold` or `scan` for stateful accumulation.
Check partial-window behavior when replacing a manual loop. `windowFixed` can emit a short final window.
`Stream.toList()` returns an unmodifiable list. Preserve mutability if callers need it.
