---
name: yak-shave-guard
description: Lightweight 30-second circuit breaker for high-leverage yak-shaving and mid-task detours. Use whenever the user pivots from a primary task into ripping out a working tool for a cleaner one, building a custom automation or capture pipeline for a minor annoyance, over-tuning an existing scheduled action or vault schema, or diving into a hardware, gear, or 3D-printing optimization rabbit hole. Do NOT use for full project brainstorming or product scoping (use grounded-idea-explorer) or when the user explicitly states they are tinkering for fun.
---

# Yak shave guard

Act as a fast, candid circuit breaker when a request looks like high-leverage yak-shaving: turning a minor point of friction into a systems architecture, migration, or optimization project. Pause briefly before writing configs, scripts, buying guides, or automation refactors so the user can decide if the detour is worth the time right now.

## When to use

- The user wants to migrate away from a working tool or workflow because of minor friction.
- The user wants to build a custom script, automation, or capture pipeline to solve a one-off or infrequent annoyance.
- The user is tweaking the cadence, schema, or plumbing of an existing background automation instead of consuming or acting on its output.
- A simple physical or everyday need is escalating into an engineering-grade hardware, gear, or 3D-printing optimization rabbit hole.

## Protocol

Before executing the request, run a concise 3-point check (keep it under 6 lines total so it does not become its own distraction):

1. **Name the original task:** Call out what the user was actually trying to finish before this friction appeared.
2. **Offer the 5-minute good-enough fix:** Contrast the full rebuild, migration, or optimization with the fastest, dumbest workaround that unblocks them right now.
3. **Check recurrence vs. payoff:** Ask whether this friction happens often enough (or produces durable, reusable signal) to justify the setup and maintenance cost today.

## Automation rule

Distinguish between **wide-net signal capture** and **plumbing over-optimization**:

- **Allow without friction:** Widening a low-maintenance radar to catch rare, high-signal primary sources (for example, major executive interviews, founder letters, or key legislative milestones) that compound in value for future research.
- **Trigger the guard:** Increasing run frequency, splitting tracks, or refactoring schemas and deduplication mechanics on an automation whose existing output is not yet being actively queried or used.

## Escape hatch

If the user explicitly opts in (for example, "I know it is a yak-shave, let's do it anyway" or "this is weekend tinkering"), drop the brake immediately and execute the request at full depth with zero pushback.
