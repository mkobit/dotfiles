# Obsidian CSS presentation and styling guidelines

Use this reference when styling Obsidian Bases views or recurring note archetypes (such as recipes, purchases, or dashboards) so content stays portable and presentation stays decoupled.

## Core principles

1. **Pure content, decoupled presentation:** Keep `.md` prose and `.base` files free of inline `<style>` tags or `style="..."` HTML attributes. Put visual styling in `.obsidian/snippets/*.css` files.
2. **Low cardinality, minimal sprawl:** Reuse existing snippets and `cssclasses` before minting new ones. Keep a small, durable set of reusable archetypes (kebab-case, e.g., `headlines-dashboard`, `recipe-card`, `purchase-log`) instead of per-note or one-off CSS files. Check `.obsidian/snippets/` before creating a new file.
3. **Theme support with Obsidian CSS variables:** Use Obsidian's built-in theme variables (`--text-normal`, `--text-muted`, `--background-secondary`, `--background-modifier-border`, `--interactive-accent`, `--font-ui-smaller`, `--radius-m`) rather than hardcoded light/dark hex palettes. Check contrast in the vault's active theme and use these variables to support both light and dark modes.

## Scoping patterns

- **Markdown notes & embedded Bases (`cssclasses`):** Add `cssclasses: [<archetype>]` in frontmatter and prefix snippet selectors with `.<archetype>` so styling applies only to matching notes (and any `![[*.base#View]]` embedded inside them).
- **Standalone `.base` files:** Scope selectors to a stable formula attribute. Use a formula name unique to the target view, for example `.bases-cards-property[data-property="formula.example_summary"]`.
- **Bases Cards height rule:** Obsidian computes Cards row height in JavaScript from the number of properties in `order:`. Pack repetitive metadata into a single compact formula (e.g., `byline`) inside `.base` first, then use CSS for 2-line title wrapping, hiding redundant labels, typography, and spacing.

## Deployment and activation

- Save new or updated `.css` snippets under `.obsidian/snippets/`.
- Whenever a **brand-new** snippet file is created, remind the user to enable it once under **Settings → Appearance → CSS snippets**.
