---
name: open-format-docs
description: Default to open, filesystem-portable formats (raw Markdown with YAML frontmatter, CSV, JSON/JSONL, Obsidian Bases .base, and JSON Canvas .canvas) instead of proprietary document formats when writing, drafting, exporting, or saving documents, notes, specs, reports, research briefs, or structured data files.
---

# Open format docs

Default to open, filesystem-portable formats (raw Markdown with YAML frontmatter for written content; CSV, JSON/JSONL, Parquet, or SQLite for scriptable data) instead of proprietary document formats, so every file works cleanly in Obsidian, local editors, and Python/pandas workflows.

## Format routing

Pick the simplest open format that fits the artifact:

1. **Written prose, specs, research, plans, notes, drafts, logs, and diagrams:** Create raw `.md` files (with **Mermaid** code blocks for diagrams). Follow the project or vault conventions for filenames and metadata. For Obsidian vault notes, use [`references/markdown-notes.md`](references/markdown-notes.md) for defaults. In vault notes, use relative, `%20`-encoded Markdown links in the body (`[Display text](../folder/Example%20note.md)`) and quoted `"[[wikilinks]]"` in typed frontmatter predicates such as `related`.
2. **Software projects:** Keep project code and documentation in the repository. Use a vault for related notes when the user requests it.
3. **Obsidian views and programmatic canvases:** Use `.base` (Obsidian Bases) or `.canvas` (JSON Canvas, primarily for programmatic layouts). For syntax, load the matching Obsidian Markdown, Obsidian Bases, or JSON Canvas skill if available. Otherwise, consult the public format documentation.
4. **Presentation and CSS:** Load [`references/obsidian-css-presentation.md`](references/obsidian-css-presentation.md) when styling a note archetype or Base view.
5. **Tabular and structured data:** Default to `.csv` or `.json` / `.jsonl` for nested or append-only records. Use `.parquet` or `.sqlite` for larger typed or multi-table datasets.
6. **Live collaborative trackers:** Spreadsheets remain acceptable when interactive spreadsheet UI, formulas, or dropdown chips are wanted, since they export cleanly to `.csv`.
