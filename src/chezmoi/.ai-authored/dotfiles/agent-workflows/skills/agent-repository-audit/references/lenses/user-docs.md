# Lens: `user-docs`

## Target surfaces

- `README.md`, `docs/**`, `CHANGELOG.md`, `CONTRIBUTING.md` (user-facing portions), and public manifests/entry points (`package.json`, `manifest.json`, CLI `--help`/parser definitions, config schemas).

## What to flag

- **Missing core orientation or status:** README omits what/why/who or leaves maturity/host requirements unclear when manifests impose strict constraints (e.g., `minAppVersion`, `engines`).
- **Missing install & quickstart for actual distribution surface:** No copy-pasteable install path or first-run workflow matching how users actually get the project (e.g., npm, BRAT/Obsidian Community Plugins, GitHub Releases, filter subscription URL).
- **Missing concrete usage examples or config reference:** Exposed commands, UI views, settings schemas, or env vars exist in code without a realistic example or defaults reference.
- **Missing troubleshooting for non-obvious failure modes:** Code surfaces explicit prerequisites, permissions, or error recovery paths users cannot infer on their own.

## Refusal rules

- Do **not** flag missing documentation for internal developer-only modules, private helpers, or unexported APIs.
- Route factual contradictions between existing docs and code to `doc-drift`, and missing/broken screenshots or media to `visual-media`.

## Execution mode boundaries

- `human-required`: Defining unstated project maturity/support status, licensing/governance choices, or external release/marketplace links not present in the repository.
