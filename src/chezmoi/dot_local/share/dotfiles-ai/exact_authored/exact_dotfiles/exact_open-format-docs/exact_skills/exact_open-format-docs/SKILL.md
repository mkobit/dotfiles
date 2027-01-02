---
name: open-format-docs
description: >-
  Choose open, filesystem-portable formats when writing, drafting, exporting, or saving documents, notes, specs, reports, research briefs, or structured data files.
---

# Open format docs

Use open file formats that work in local editors and common data tools.

## Choose a format

Pick the simplest open format that fits the artifact.

- **Written content:** Use Markdown files, with YAML frontmatter when metadata is useful.
  Use Mermaid code blocks for diagrams.
  Follow the project conventions for filenames and metadata.
- **Software projects:** Keep project code and documentation in the repository.
  Use a vault for related notes when the user requests it.
- **Spatial documents:** Use JSON Canvas `.canvas` files when the user needs a portable node-and-edge canvas.
  Load the JSON Canvas skill for syntax when available.
  Otherwise, consult the [JSON Canvas specification](https://jsoncanvas.org/spec/1.0/).
- **Tabular and structured data:** Use CSV for simple tables.
  Use JSON or JSONL for nested or append-only records.
  Use Parquet or SQLite for larger typed or multi-table datasets.
- **Live collaborative trackers:** Use a spreadsheet when the user needs an interactive spreadsheet UI, formulas, or dropdown chips.
  Spreadsheets export cleanly to CSV.

## Obsidian authoring references

When authoring Obsidian vault notes or Bases views, follow the [vault authoring conventions](references/markdown-notes.md).
For styling a recurring note type or Bases view, use the [CSS presentation reference](references/obsidian-css-presentation.md).
