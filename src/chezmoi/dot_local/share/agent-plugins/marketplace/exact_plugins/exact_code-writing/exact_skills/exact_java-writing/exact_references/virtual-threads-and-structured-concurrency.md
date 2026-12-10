# Virtual threads and structured concurrency

`Executors.newVirtualThreadPerTaskExecutor()` is stable in JDK 21 ([JEP 444](https://openjdk.org/jeps/444)).
Replacing a bounded thread pool removes that concurrency limit. Use an explicit limit if the old pool protects a shared resource.

The JDK 25 structured concurrency preview ([JEP 505](https://openjdk.org/jeps/505)) uses `Joiner` with `StructuredTaskScope.open`.
Earlier previews used `ShutdownOnFailure` and `ShutdownOnSuccess`.
Check the JEP and `--enable-preview` flags for the exact target release before using it.
