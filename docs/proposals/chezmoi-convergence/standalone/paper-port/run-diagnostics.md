---
title: "Find what slowed a run"
status: draft
questions: [Q12, Q16, Q18]
decisions: [D08]
---

# Find what slowed a run

The [chezmoi friction notes](../../../../chezmoi-friction.md#runtime-measurements) describe a run that can spend time reading sources, downloading archives, running filters, and launching child processes. A total duration tells the operator that the run was slow. It cannot show which step delayed it.

[Bazel's Build Event Protocol](https://bazel.build/remote/bep) supplies structured results to other tools. Its [JSON trace profile](https://bazel.build/advanced/performance/json-trace-profile) shows timing and overlap. [Buck2's event log commands](https://buck2.build/docs/users/commands/log/) answer “what ran?” and “what was on the critical path?” Use these as separate views of a run. The library can provide one event stream that a terminal, a web host, or a local report can consume.

## Trial contract

Instrumentation belongs to the library and its providers. The same Starlark declarations work with or without tracing. Measure from startup through source loading, composition, planning, staging, and apply. Attribute provider work to the same rule IDs that appear in the plan. Time source loading and lock waits even when a plan cannot yet exist.

- Report the current phase or operation and its elapsed time while it runs. Show why it is waiting when the reason is known: a lock, a dependency, an available worker, or a child process.
- Record what started and finished using a monotonic clock. Include run and operation IDs, parent and dependency IDs where known, and a result such as cache hit, unchanged, skipped, blocked, failed, or completed. Distinguish a successful child exit from a separately verified result.
- Show total wall time, the longest individual steps, and which steps delayed completion when the recorded dependencies and waits support that claim. Account for overlap. Show unattributed time when the trace has gaps. A provider that does not expose child events appears as one timed operation.
- Make file export explicit. Keep rendered bytes, secrets, environment variables, and raw command arguments out of routine events. Use safe labels for private paths and URLs. Mark interrupted or truncated traces incomplete.

Consider one versioned event stream with summary and timeline adapters, or a small results stream plus a separate detailed trace. Compare event volume, compatibility across embedded hosts, and what remains useful after interruption. The export format and capture defaults remain open.

## Paper journey

Use the [editor deployment](action-graph.md#trial-declarations) with a synthetic overlay. These times are illustrative. The run spends 2 seconds waiting for the destination lock and 1 second reading and composing sources. After that, an independent shell render and a helper fetch can overlap.

| Operation | Run interval | Report |
| --- | --- | --- |
| Destination lock | 0–2 s | Waiting for another run |
| Read and compose the base and overlay | 2–3 s | Complete |
| Fetch the pinned helper; verify, filter, and place it | 3–10 s | Cache miss; 6 s fetch, 1 s local work |
| Render the unrelated shell config | 3–8 s | Complete; overlaps the helper fetch |
| Write the editor settings | 10–11 s | Complete |
| Register the editor | 11–15 s | Failed; child exit 3; dependent verification blocked |

While the run waits, the operator sees the lock wait. At the end, the report shows **15 s wall time**, highlights the helper as the longest operation, and explains why the shell render did not delay this run. The operator can see that settings were written and registration failed. The report does not imply rollback.

On a warm run, a cache hit can remove the fetch from the slow path. Report cache results for the verified archive and filtered output separately. A cached archive can still need a filter. A preview reports the work it actually measured and marks live effects as not run. If the process stops during registration, a saved partial trace can show the last recorded start event. It has no inferred exit code or success. The next plan reads current state before recommending a retry.

Repeat with two host packages that select the same skill from a pinned archive. The report should tell the operator whether both placements reused one filtered result or invoked the filter twice. Compare reuse when the pin, selection, and filter version match with a run that changes one of those inputs. See [Q13](../questions/q13.md) for invalidation.

Use the [manual import case](manual-actions.md#paper-journey) to distinguish active machine work from a wait for operator input.
