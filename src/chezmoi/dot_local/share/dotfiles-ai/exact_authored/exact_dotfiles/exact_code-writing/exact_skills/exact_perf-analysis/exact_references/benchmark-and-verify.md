# Benchmark and verify

## Keep the evidence

Give each capture its own directory. Save the raw output, the exact command, the revision of the target, and the summary script with its output.
Do not overwrite a capture. If a summary is wrong, correct the script and run it again on the same raw file.

## Check the layers

Count samples by the origin of the leaf frame, and check that the layer counts add up to the total. Add an `unknown` layer for frames that no rule matches.
Compare the counts with a direct search of the stacks. For example, `stackcollapse-perf.pl --kernel` adds `_[k]` to kernel functions, and a classifier that expects `[k]` at the start of the name finds none.

If a layer has no frames at all, look for a capture limit:

- With `perf_event_paranoid` at 2 or more, a user without `CAP_PERFMON` cannot profile the kernel.
- An event with the `:u` modifier records only user space.
- Hidden or missing symbols can appear as `[unknown]` or as addresses.
- A CPU profile does not show time that a thread waits. Use wall-clock or off-CPU data for that.

Report such a layer as not measured, not as 0%.

## Compare before and after

1. Measure the current version several times, at least five if the run is short. The spread of these runs is the noise.
2. Apply one row of the table. Then measure with the same workload, input, machine, and settings, and alternate the versions.
3. Verify that the measured process runs the new build or setting. Read the value from the process or its admin interface, not only from the file.
4. Report the number of runs and the range, not only the best run or one mean.
5. Measure the cost in the trade-offs column too, such as memory for a cache.
6. Capture a new profile and count the layers again. The time can move to another layer.

If the gain is not larger than the noise, report that and propose to revert the change.
Compare the measured gain with the expected gain in the table. If they are very different, find the reason before you start the next row.
