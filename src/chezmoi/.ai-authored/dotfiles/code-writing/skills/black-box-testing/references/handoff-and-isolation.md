# Test isolation

Give the test author public declarations, the expected behavior, and relevant fixtures.
If public declarations share a file with private bodies, extract just the signatures, types, and documentation.
Give the author line ranges for any further reads of that file; exclude all implementation and helper bodies.
Use short tracebacks when available (for example, `pytest --tb=short`) so a test failure does not reveal the implementation.

A compile or import failure permits a test-side fix from the same evidence.
If a test fails its contract assertion, return the failing case to the coordinator.
Do not read private bodies or change the expected outcome to match the implementation.
Report which evidence the author read and which tests failed so the coordinator can check isolation.
