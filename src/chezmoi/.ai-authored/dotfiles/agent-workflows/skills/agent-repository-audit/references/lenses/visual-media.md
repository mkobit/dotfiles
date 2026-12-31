# Lens: `visual-media`

## Target surfaces

- Media references in `README.md`, `docs/**`, and public web templates/pages (Markdown images, HTML `<img>`/`<video>`/`<picture>` tags, OpenGraph/social preview tags, relative paths, external image/video URLs).
- Cloned static image assets (`.png`, `.jpg`, `.jpeg`, `.webp`, `.svg`) referenced by docs/pages or stored in `assets/`, `public/`, `static/`, `docs/`, `images/`, `media/`.

## What to flag

### Tier 1 — Static Checks (Always Run)
- **Broken media references:** Missing relative asset paths or external asset URLs returning errors/404s.
- **Accessibility defects:** Missing or empty `alt` text on meaningful images (excluding decorative status badges).
- **Badge-only visual surface (`ui-plugin` / `web-app`):** README has only shield/status SVG badges with zero screenshots or UI previews.
- **Missing archetype-appropriate visuals:**
  - `ui-plugin` / `web-app` / `website`: Missing hero screenshot, key feature visuals, or broken/missing social preview (`og:image`) on public websites.
  - `cli-or-tool` (visual/interactive): Missing terminal output capture or CLI demo (e.g., VHS tape / asciinema cast).

### Tier 2 — Capped Static Image Inspection (Max 5 Assets)
- Inspect **at most 5** key cloned PNG/JPG/WebP assets with an available image viewer, prioritizing hero/README screenshots and primary feature views. Record skipped assets in `skipped_or_failed_fetches`.
- Flag only clear, objective defects:
  - **UI/doc staleness:** Screenshot depicts removed tabs, renamed labels, or layouts contradicting current UI code.
  - **Legibility defects:** Clipped text, severely low resolution, or broken dark/light contrast making UI labels unreadable.

## Refusal rules

- **No video/GIF frame analysis:** Never attempt to inspect or guess the contents of `.mp4`, `.webm`, `.mov`, or `.gif` files—record them as `unverified` in `skipped_or_failed_fetches`.
- Do **not** demand UI screenshots on purely headless libraries, `data-or-filter-set`, or `personal-agent-harness` repos.
- Do **not** flag subjective design, color, or aesthetic preferences on legible, accurate screenshots.

## Execution mode boundaries

- `agent-with-tooling`: Capturing or regenerating scriptable missing/stale visuals (`required_tools`: e.g., `playwright` for deterministic UI/website screenshots, `vhs` or `asciinema` for CLI demos).
- `human-required`: Live narrative walkthrough recordings, complex manual/authenticated UI captures, or custom brand/illustration assets.
