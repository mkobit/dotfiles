# Output format

## 1. Audit coverage header

Key-value block capturing scan provenance:

- `repo`: `<owner>/<repo>`
- `branch`: scanned branch name
- `commit_sha`: full commit SHA, or `unknown` if unavailable
- `timestamp`: ISO-8601 timestamp
- `detected_archetype`: classified archetype (note if user-overridden)
- `lenses_run`: active lenses (note if user-specified subset)
- `coverage_status`: `complete` | `partial` | `degraded`
- `files_inspected`: count + key directories/surfaces
- `skipped_or_failed_fetches`: paths, capped/unverified media assets, or `none`
- `beads_sync_status`: `read` | `not_found` | `dolt_binary_unsupported` | `inaccessible` | `skipped`
- `adversarial_review`: `passed` | `revised` | `skipped (<reason>)` (`passed` = all items confirmed; `revised` = items edited, dropped, or moved to Section 3)

### Optional ownership and alignment table

Include a compact read-only table immediately under Section 1 **only when** changes span multiple files or owners (e.g., shared contracts, config + docs/skills). Omit it for isolated single-file findings.

| Concern | Canonical Owner | Why This Owner |
| :--- | :--- | :--- |
| `<shared contract or surface>` | `<single canonical file/module>` | `<why this file owns it and why sibling files delegate instead of duplicating>` |

## 2. Implementation queue by batch

Group items into coherent, independently mergeable **Batches** (`Batch 1`, `Batch 2`, ...) so local agents can execute each batch as a clean PR or task group without tangling coupled work with unrelated hygiene.

### Batching and ordering rules

- **Same batch:** Items that share a contract, touch coupled files, or must land together to keep code, config, docs, or tests consistent.
- **Separate batch:** Independent cleanup, stale-doc repairs, or unrelated surfaces that can merge or be deferred without blocking higher-priority work.
- **Batch order:** Highest priority first (`P1` -> `P2` -> `P3`), breaking ties by smaller blast radius (`docs-only` -> `localized` -> `cross-cutting`).
- **In-batch order:** Dependency order—foundational contract or canonical owner first, callers/dependents after.

### Batch header format

Hoist shared pre-flight probes and verification commands to the batch level so individual items do not repeat them:

````markdown
### Batch 1 — <Short PR-sized theme> (`P1` · `agent-ready` or `agent-with-tooling (<tools>)`)

- **Why grouped:** <1 sentence explaining the shared contract/coupled files, or why this batch is isolated from other batches.>
- **Shared Pre-Flight:**
  ```sh
  <read-only command(s) to verify HEAD state before editing any item in this batch>
  ```
- **Shared Verification:**
  ```sh
  <command(s) or checks proving the batch as a whole passes after all items are applied>
  ```
````

*Static-audit rule:* Because this audit is static and cannot assert live execution outcomes, any runtime, build, test, or CLI claim MUST have a local pre-flight probe (in **Shared Pre-Flight** when shared across the batch, or in **Item Check** when unique to one item).

### Item format

Keep each item scannable—do **not** emit a 10-bullet metadata wall. Use a single compact metadata line (ending with a deterministic `<lens>:<canonical_path>:<symbol_or_claim>` fingerprint for downstream deduplication) followed by only the fields the local agent needs:

````markdown
#### AUD-01 — <Crisp action title>

`P1` · `<lens>` · `docs-only|localized|cross-cutting` · `agent-ready|agent-with-tooling (<tools>)` · `<lens>:<canonical_path>:<symbol_or_claim>`

- **Issue:** <1–2 sentences stating the exact defect or gap with inline `path:lines` (or symbol/URL) evidence verified at `commit_sha`.>
- **Exact Change:** <Concrete surgical edit—exact file, section/line range, and a short literal diff, before/after snippet, or tight bullet spec instead of vague prose. Explicitly note sibling coordination or negative boundaries in the batch, e.g., "Depends on AUD-01" or "Do not duplicate in `path/to/caller.md`; it delegates here.">
- **Item Check:** *(Omit unless this item needs a probe or verification check beyond the batch's Shared Pre-Flight / Shared Verification.)*
- **Beads Overlap Note:** *(Omit unless `.beads/issues.jsonl` contained a similar item; non-authoritative soft reference.)*
````

## 3. Decisions and captures that require a person

List every `human-required` item here so Section 2 stays unblockable for local agents:

````markdown
### HUM-01 — <Crisp decision or capture title>

`<lens>` · `<lens>:<canonical_path>:<symbol_or_claim>`

- **Evidence:** <Verified `path:lines` or symbol showing why human judgment or manual capture is required.>
- **Decision or Capture Needed:** <Concrete question with bounded options (noting affected `AUD-NN` items, if any) or exact manual asset to capture.>
- **Beads Overlap Note:** *(Omit unless `.beads/issues.jsonl` contained a similar item.)*
````
