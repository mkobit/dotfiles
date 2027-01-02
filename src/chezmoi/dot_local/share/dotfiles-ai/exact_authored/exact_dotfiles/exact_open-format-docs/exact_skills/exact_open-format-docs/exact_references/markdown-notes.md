# Obsidian Markdown note conventions

Use these defaults when writing Obsidian vault notes or creating a Base view.
Follow the vault's existing conventions when it defines them.
Check its root `AGENTS.md` or schema documentation before changing the vault taxonomy or folder conventions.
If no folder rules exist, group related notes by project, thread, or initiative.

## File granularity and linking

- Split broad topics into multiple small, focused Markdown files when distinct concepts, decisions, or references stand on their own.
- Use a different link syntax in each part of a note:
  - **Note body:** Use standard relative CommonMark links with a URL-encoded destination (spaces become `%20`) and the `.md` extension, for example `[Display text](../folder/Example%20note.md)`.
    Resolve the path from the folder of the note that contains the link.
    Do not use `[[wikilinks]]` for body links.
    Relative Markdown links follow Open Knowledge Format (OKF) v0.3 and work in other Markdown tools.
    They also keep Obsidian's native links, backlinks, Graph View, and rename updates.
  - **YAML frontmatter:** Express typed note-to-note relationships as top-level predicate properties (`related`, `part_of`, `derived_from`, `references`, `supersedes`) containing YAML lists of quoted `"[[wikilinks]]"`.
    Do not use Markdown links here, because Obsidian does not index them in properties without a plugin.
    Keep the predicates at top level, because nested YAML causes `[object Object]` backlink issues.
    Quoted top-level wikilinks work natively in Properties, Backlinks, Graph View, and Bases.
    Obsidian updates them on rename.
- In frontmatter, use canonical names for entity hub notes (`"[[Example topic]]"`) and `"[[YYYY-MM-DDTHH-MM-SS Filename|Display title]]"` for timestamped notes.
  Keep external URLs under `source:` or in the note body rather than as wikilinks.

### Obsidian link settings

Set these keys in the vault's `.obsidian/app.json` so that links Obsidian creates in note bodies match this convention.
Keep the file's other keys.

```json
{
  "useMarkdownLinks": true,
  "newLinkFormat": "relative"
}
```

In **Settings → Files and links**, set **Use [[Wikilinks]]** to off and set **New link format** to **Relative path to file**.

## Filename, identity, and casing

- Name timestamped notes `YYYY-MM-DDTHH-MM-SS <friendly summary>.md` using local time and hyphens in the time portion for filesystem safety.
  For example, use `2025-01-01T09-00-00 Example note.md`.
- Set `aliases` in frontmatter to the clean, timestamp-free canonical title.
- Always use sentence case for Markdown headings, filenames, and `aliases`.
  Capitalize only the first word, proper nouns, and acronyms.
  Do not use Title Case.

## Frontmatter, authorship, and provenance

- **Nest metadata under `meta:` and `source:`** as the vault standard, because Bases formulas and nested-property plugins read them cleanly.
  Keep typed link predicates at top level as described in [File granularity and linking](#file-granularity-and-linking).
- **Separate low-cardinality grouping dimensions from high-cardinality values.**
  - **Low-cardinality grouping dimensions** keep values tight and reusable so Bases `groupBy`, filters, and dashboards stay clean.
    - **Domain:** Encode the domain in the top-level vault folder.
      Do not duplicate `domain` in YAML.
      Add `meta.domains` as a list only when a note genuinely spans multiple domains.
    - `meta.kind` records the note role, such as `concept`, `reference`, `decision`, `guide`, `log`, `clipping`, `idea`, `project`, or `research`.
    - `meta.lifecycle` records maturity or state, such as `inbox`, `active`, `evergreen`, or `archived`.
    - `meta.authorship` is `human`, `hybrid`, or `ai`.
      Default to `human` when ambiguous.
      Never rewrite, condense, or split human prose autonomously.
      Normalize frontmatter or links only.
    - `tags` use lowercase slash-hierarchical facets without `#`, such as `software/architecture` or `making/3d-printing`.
      Keep top-level prefixes controlled.
  - **High-cardinality identifiers, provenance, and typed links** are unbounded and support search, traceability, and graph edges.
    - `aliases` stores canonical timestamp-free titles.
    - `meta.created`, `meta.updated`, `meta.generated.at`, and `meta.verified.at` use quoted ISO 8601 local time with an explicit numeric UTC offset (`"YYYY-MM-DDTHH:MM:SS±HH:MM"`) when present.
      See [Timestamp offsets](#timestamp-offsets).
    - `meta.provenance` records a `surface`, such as `web`, `cli`, or `editor`.
      It can include an optional `run_id` for scheduled automations.
      It can include an optional `model` only when runtime metadata verifies it.
      Never guess or fabricate a model version.
    - `source:` stores `title`, `url`, and `author` for web clippings, articles, papers, or imported documents.
    - Top-level typed link predicates are `related`, `part_of`, `derived_from`, `references`, and `supersedes` with quoted `"[[wikilinks]]"` values.
- **Keep frontmatter minimal:** Do not add Schema.org `@type` fields, JSON-LD contexts, mandatory UUIDs, or empty `null` placeholders.
  Reuse existing low-cardinality `meta.kind` and tag values when already in context or during curation.
  Do not run extra vault reads on routine writes.

This example uses synthetic dates and links.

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

- Use the offset in effect on the timestamp's own date, not today's.
  For `America/Chicago`, use `-06:00` in standard time (`"2026-12-30T08:08:35-06:00"`) and `-05:00` in daylight time (`"2026-07-01T08:08:35-05:00"`).
- Quote the value.
  Some YAML parsers, such as `js-yaml`, convert an unquoted timestamp to a `Date` and lose the original offset.
- Obsidian ignores the offset when it displays a Date & time property.
  An edit in the Properties UI or through `processFrontMatter` can rewrite the value as offset-free local time.
  See [Obsidian Forum #67142](https://forum.obsidian.md/t/67142) and [Obsidian Forum #65537](https://forum.obsidian.md/t/65537).
- To repair an offset-free value, keep its local date and time and append the offset for the vault's time zone on that date.
- Filenames stay offset-free, because Windows does not allow colons in filenames.

## Note and view syntax

Use `.base` files for standalone Bases view definitions over local Markdown notes.
For file syntax and examples, use the matching `obsidian-markdown` or `obsidian-bases` skill when available.
Otherwise, consult the public format documentation.
Apply the vault schema to your changes.
