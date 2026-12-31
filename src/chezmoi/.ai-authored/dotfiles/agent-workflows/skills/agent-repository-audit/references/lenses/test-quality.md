# Lens: `test-quality`

## Target surfaces

- Test suites and harnesses: `tests/**`, `test/**`, `__tests__/**`, `e2e/**`, `*.test.*`, `*.spec.*`.
- Production code under test (public entry points, parsers, state transitions, error handlers).
- Test runner & CI configs: `package.json`, `vitest.config.*`, `jest.config.*`, `playwright.config.*`, `pytest.ini`, `pyproject.toml`, `quality-ratchet.yaml`, `.github/workflows/**`.

## What to flag

Focus on blind spots common in agent-authored test suites:

- **Tautological / mock-heavy tests:** Tests mirroring implementation internals (asserting private helper calls, exact mock call counts, or mocked return values fed back into assertions) instead of observable behavior.
- **Missing end-to-end user-journey coverage:** Unit tests exist in `tests/`, but core user workflows (install/load, primary command, UI flow, serialization round-trip) lack integration or `e2e/` coverage.
- **Missing boundary-value tests:** Public functions, parsers, or validators lack tests for `null`/`undefined`, empty strings/collections, zero/negative values, extremes, or malformed inputs.
- **Untested error, `catch`, and fallback paths:** Explicit `try/catch`, retry, timeout, or fallback branches in production code have no test exercising the failure condition.
- **Weak or wrong-oracle assertions:** Tests asserting only "does not throw", `toBeDefined()`, or truthiness without verifying output invariants, side effects, or error types.

## Refusal rules

- Do **not** demand arbitrary 100% line/branch coverage or unit tests for trivial getters, type definitions, or boilerplate.

## Execution mode boundaries

- `agent-with-tooling`: Adding or updating `e2e/` or environment-dependent integration tests (`required_tools`: e.g., `playwright`, `docker`, repo test runner).
- `human-required`: Defining expected behavior when an untested edge case or error path has no specified contract in code or docs.
