# Software and workflows lens

Apply these checks during Step 2 when evaluating software tools, scripts, apps, automations, or personal/team workflows.

## Failure modes to probe

- **Build vs. compose:** Can an existing CLI, OS feature, cron job, or small glue script cover 80% of the need without owning a new codebase?
- **Maintenance and dependency tax:** Flag auth tokens, brittle scrapers, third-party API churn, plugin ecosystems, and sync/state bugs that outlive the weekend build.
- **Second-system effect:** Call out rewrites or custom replacements of working tools when the real pain is a narrow configuration or workflow gap.
- **Premature abstraction:** Cut plugin architectures, multi-tenant layers, custom DSLs, and "future-proof" schemas before a single concrete use case is proven.
- **Adoption and habit decay:** Identify manual data-entry steps, context switches, or review rituals that users (or the author) will stop doing after two weeks.
