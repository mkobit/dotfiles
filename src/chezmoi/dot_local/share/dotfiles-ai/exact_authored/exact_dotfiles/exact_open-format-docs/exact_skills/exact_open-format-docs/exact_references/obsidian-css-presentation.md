# Obsidian CSS presentation and styling guidelines

Use this reference when styling Obsidian Bases views or recurring note archetypes, such as recipes, purchases, or dashboards.
This keeps content portable and presentation decoupled.

## Core principles

**Pure content, decoupled presentation:** Keep Markdown prose and `.base` files free of inline `<style>` tags or `style="..."` HTML attributes.
Put visual styling in `.obsidian/snippets/*.css` files.

**Low cardinality, minimal sprawl:** Reuse existing snippets and `cssclasses` before creating new ones.
Keep a small, durable set of reusable archetypes, such as `headlines-dashboard`, `recipe-card`, or `purchase-log`, instead of per-note or one-off CSS files.
Use kebab case for archetype names.
Check `.obsidian/snippets/` before creating a new file.

**Theme support with Obsidian CSS variables:** Use Obsidian's built-in theme variables instead of hardcoded light or dark hex palettes.
Examples include `--text-normal`, `--text-muted`, `--background-secondary`, `--background-modifier-border`, `--interactive-accent`, `--font-ui-smaller`, and `--radius-m`.
Check contrast in the vault's active theme.
Use these variables to support both light and dark modes.

## Scoping patterns

- **Markdown notes and embedded Bases (`cssclasses`):** Add `cssclasses: [<archetype>]` in frontmatter.
  Prefix snippet selectors with `.<archetype>` so styling applies only to matching notes and any `![[*.base#View]]` embedded inside them.
- **Standalone `.base` files:** Scope selectors to a stable formula attribute.
  Use a formula name unique to the target view, for example `.bases-cards-property[data-property="formula.example_summary"]`.
- **Bases Cards height rule:** Obsidian computes Cards row height in JavaScript from the number of properties in `order:`.
  Pack repetitive metadata into a single compact formula, such as `byline`, inside the `.base` file first.
  Then use CSS for two-line title wrapping, hiding redundant labels, typography, and spacing.

## Deployment and activation

- Save new or updated CSS snippets under `.obsidian/snippets/`.
- Whenever you create a new snippet file, remind the user to enable it under **Settings → Appearance → CSS snippets**.
