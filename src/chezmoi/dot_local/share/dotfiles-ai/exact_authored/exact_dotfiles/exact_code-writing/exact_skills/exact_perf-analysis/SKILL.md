---
name: perf-analysis
description: >-
  Find where a program spends time or resources, and rank possible speedups.
  Use to capture or interpret CPU profiles, flame graphs, kernel traces, or benchmark comparisons, or to diagnose slow code or a slow process.
  Skip for edits that only touch benchmark or profiling code.
---

# Performance analysis

## Propose, then edit

1. Keep the target code and configuration unchanged. Give the user one numbered table, sorted by expected gain:

   | # | Change | Evidence | Expected gain | Trade-offs and downsides |
   | --- | --- | --- | --- | --- |

   Name at least one cost for each change, or say what you checked to find none.
   Before you rank, compare each candidate with the open PRs and the recent commits on the default branch. The measured build can be older than both.
   Put work that is already in progress or merged in a separate list with its link, not in the table.
   If you cannot read the PRs or commits, say so above the table.
2. Edit only the rows that the user selects. Then [benchmark and verify](references/benchmark-and-verify.md) each one.

## Summarize before you reason

Save the raw profiler output to a file and do not change it. Write filtered or folded data to new files.
Compute totals and top entries with a command or script, and reason from that summary. Do not estimate shares from raw output that you read or from a flame graph image.
Give the paths of the raw files with the result, so that the user can check the numbers.

## Check each layer

Before you capture or classify samples, read [benchmark and verify](references/benchmark-and-verify.md).
Before you use a breakdown by origin, such as application, runtime, library, and kernel, count the samples of each layer in the raw stacks by the rule that the breakdown states, or by leaf frame.
If a layer shows 0% but its frames are in the stacks, scan the stacks again with that rule. If the scan finds samples, the classifier is wrong. Correct it and compute all shares again, because the lost samples are in another layer.
A layer that has only caller frames can correctly have 0% by leaf frame.
If the frames are also absent from the stacks, check that the capture could record that layer before you report 0%.

## Trace a live system safely

Before you attach to a process or enable a kernel probe, read [tracing safety](references/tracing-safety.md) and check for an active tracer.
If one is active, stop. Report its owner, and do not attach, change its settings, or clear its buffers. A request to capture a profile is not approval to disturb another session.
Prefer tracepoints to kprobes, because a kprobe depends on internal kernel functions that can change between versions.
Do not use `gdb -p` or write to the memory of a live process to change a configuration value. Use the supported setting, with a restart if necessary.
