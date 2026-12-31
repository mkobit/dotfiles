# Obsidian Markdown note conventions

Use these defaults when writing Obsidian vault notes or creating a Base view. Follow the vault's existing conventions when it defines them. Check its root `AGENTS.md` or schema documentation before changing the vault taxonomy or folder conventions. If no folder rules exist, group related notes by project, thread, or initiative.

## 1. File granularity and linking

- Split broad topics into multiple small, focused `.md` files when distinct concepts, decisions, or references stand on their own.
- Use a different link syntax in each part of a note:
  - **Note body:** Use standard relative CommonMark links with a URL-encoded destination (spaces become `%20`) and the `.md` extension, for example `[Display text](../folder/Example%20note.md)`. Resolve the path from the folder of the note that contains the link. Do not use `[[wikilinks]]` for body links. Relative Markdown links follow Open Knowledge Format (OKF) v0.3, work in other Markdown tools, and keep Obsidian's native links, backlinks, Graph View, and rename updates.
  - **YAML frontmatter:** Express typed note-to-note relationships as **top-level predicate properties** (`related`, `part_of`, `derived_from`, `references`, `supersedes`) containing YAML lists of quoted `"[[wikilinks]]"`. Do not use Markdown links here, because Obsidian does not index them in properties without a plugin. Keep the predicates at top level, because nested YAML causes `[object Object]` backlink issues. Quoted top-level wikilinks work natively in Properties, Backlinks, Graph View, and Bases, and Obsidian updates them on rename.
- In frontmatter, use canonical names for entity hub notes (`"[[Example topic]]"`) and `"[[YYYY-MM-DDTHH-MM-SS Filename|Display title]]"` for timestamped notes. Keep external URLs under `source:` or in the note body rather than as wikilinks.

### Obsidian link settings

Set these keys in the vault's `.obsidian/app.json` so that links Obsidian creates in note bodies match this convention. Keep the file's other keys.

```json
{
  "useMarkdownLinks": true,
  "newLinkFormat": "relative"
}
```

In **Settings → Files and links**, these are **Use [[Wikilinks]]** set to off and **New link format** set to **Relative path to file**.

## 2. Filename, identity, and casing

- Name timestamped notes `YYYY-MM-DDTHH-MM-SS <friendly summary>.md` using local time and hyphens in the time portion for filesystem safety (e.g., `2025-01-01T09-00-00 Example note.md`).
- Set `aliases` in frontmatter to the clean, timestamp-free canonical title.
- **Always use sentence case** for Markdown headings, filenames, and `aliases` (capitalize only the first word, proper nouns, and acronyms—never Title Case).

## 3. Frontmatter, authorship, and provenance

- **Nest metadata under `meta:` and `source:`** as the vault standard (Bases formulas and nested-property plugins read them cleanly), while keeping typed link predicates at top level per Section 1.
- **Separate low-cardinality grouping dimensions from high-cardinality values:**
  - **Low-cardinality grouping dimensions** (keep values tight and reusable so Bases `groupBy`, filters, and dashboards stay clean):
    - **Domain:** Encoded by the top-level vault folder (do not duplicate `domain` in YAML; add `meta.domains` as a list only when a note genuinely spans multiple domains).
    - `meta.kind`: Note role (e.g., `concept`, `reference`, `decision`, `guide`, `log`, `clipping`, `idea`, `project`, `research`).
    - `meta.lifecycle`: Maturity/state (`inbox`, `active`, `evergreen`, `archived`).
    - `meta.authorship`: `human`, `hybrid`, or `ai` (default to `human` when ambiguous; never rewrite, condense, or split `human` prose autonomously—normalize frontmatter/links only).
    - `tags`: Lowercase slash-hierarchical facets without `#` (e.g., `software/architecture`, `making/3d-printing`), keeping top-level prefixes controlled.
  - **High-cardinality identifiers, provenance, and typed links** (unbounded, used for search, traceability, and graph edges):
    - `aliases`: Canonical timestamp-free title(s).
    - `meta.created` (and `meta.updated`, `meta.generated.at`, and `meta.verified.at` when present): Quoted ISO 8601 local time with an explicit numeric UTC offset (`"YYYY-MM-DDTHH:MM:SS±HH:MM"`). See [Timestamp offsets](#timestamp-offsets).
    - `meta.provenance`: `surface` (for example, `web`, `cli`, or `editor`), optional `run_id` for scheduled automations, and optional `model` only when explicitly verified from runtime metadata (never guess or fabricate a model version).
    - `source:` (`title`, `url`, `author`) for web clippings, articles, papers, or imported docs.
    - Top-level typed link predicates: `related`, `part_of`, `derived_from`, `references`, `supersedes` (quoted `"[[wikilinks]]"`).
- **Keep frontmatter minimal:** Do not add Schema.org `@type` fields, JSON-LD contexts, mandatory UUIDs, or empty `null` placeholders. Reuse existing low-cardinality `meta.kind` and tag values when already in context or during curation (do not run extra vault reads on routine writes).

Example note with synthetic dates and links.

```markdown
---
aliases:
  - Example note
tags:
  - example/reference
meta:
  created: "2025-01-01T09:00:00-06:00"
  kind: concept
  lifecycle: evergreen
  authorship: ai
  provenance:
    surface: editor
source:
  title: Example reference
  url: https://example.com/
related:
  - "[[2025-01-01T09-01-00 Related note|Embedded database comparison]]"
---

See the [embedded database comparison](2025-01-01T09-01-00%20Related%20note.md) for the trade-offs.
```

### Timestamp offsets

- Use the offset in effect on the timestamp's own date, not today's. For `America/Chicago`, use `-06:00` in standard time (`"2026-12-30T08:08:35-06:00"`) and `-05:00` in daylight time (`"2026-07-01T08:08:35-05:00"`).
- Quote the value. Some YAML parsers, such as `js-yaml`, convert an unquoted timestamp to a `Date` and lose the original offset.
- **Accepted trade-off:** Obsidian ignores the offset when it displays a Date & time property ([Obsidian Forum #67142](https://forum.obsidian.md/t/67142)). An edit in the Properties UI or through `processFrontMatter` can rewrite the value as offset-free local time ([#65537](https://forum.obsidian.md/t/65537)). Most notes are created and curated by agents, so the vault accepts this risk. Vault validation reports missing offsets in `.automations/reports/vault-validation.json`, and cursor-based curation sweeps repair them.
- To repair an offset-free value, keep its local date and time and append the offset for the vault's time zone on that date.
- Filenames stay offset-free (Section 2), because Windows does not allow colons in filenames.

## 4. Obsidian file formats

For file syntax and examples, use the available `obsidian-markdown`, `obsidian-bases`, or `json-canvas` skill or consult the public format documentation. Apply the vault schema to your changes.

## 5. Machine-generated files and archives

- Put machine-generated reports in `.automations/reports/`.
- Move superseded or retired originals to `.automations/curation-archive/<YYYY-MM-DDTHH-MM-SS>/` instead of deleting them.
- Do not index or normalize notes in folders that start with `.`. Obsidian ignores these folders, so their files stay out of search, links, and Bases.
