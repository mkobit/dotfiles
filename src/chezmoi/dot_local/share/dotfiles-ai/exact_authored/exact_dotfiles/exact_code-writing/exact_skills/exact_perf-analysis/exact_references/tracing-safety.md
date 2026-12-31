# Tracing safety

## Check for an active tracer

Do these checks on the host that runs the target. In a container, the host can have tracers that you cannot see.
The tracefs path is `/sys/kernel/tracing`, or `/sys/kernel/debug/tracing` on older systems.

| Check | Active if |
| --- | --- |
| `current_tracer` | The value is not `nop`. |
| `set_event`, `kprobe_events`, `uprobe_events` | The file has an entry. |
| `instances/*/` | An instance has a tracer or an event in the same files. |
| `TracerPid` in `/proc/<pid>/task/*/status` | The value is not `0`. Another tool, such as `strace` or a debugger, holds the process. |
| Process list | A `perf`, `trace-cmd`, `bpftrace`, or BCC process runs. |
| `bpftool prog show` | A program has the type `kprobe`, `tracepoint`, `raw_tracepoint`, `perf_event`, or `tracing`. |

`tracing_on` is not evidence, because it can be `1` when no tracer runs.
A file that you cannot read gives no result, and tracefs is normally readable only by root. Report the files that you could not read.
Then ask before you attach, except to sample the user's own process on the user's own machine when the process list and `TracerPid` show no tracer.
On a shared or production host, or for a kernel probe, always ask if the check is incomplete.

These actions damage the session of another user:

- A read of `trace_pipe` consumes its events.
- A change to `current_tracer` clears the ring buffer. A shell redirect to `trace` also clears it.
- `trace-cmd reset` turns off all tracing.

An entry can be left over from a stopped session, and a monitoring agent can keep programs loaded.
Report what you found and let the user decide. Do not remove it yourself.
Until then, use existing captures or metrics that do not attach to the process.

## Select a probe

Use the first kind that can answer the question:

1. Counters and sampling, such as `perf stat` and `perf record -F 99`.
2. Tracepoints. List them with `perf list tracepoint` or `bpftrace -l 'tracepoint:*'`.
3. A kprobe, only if no tracepoint has the data. Say why, and check that the function exists on the running kernel.

Set a time limit and a target PID for each capture. Start with a short capture, because a probe on a frequent event can slow the target.
Remove only the probes that you added.

## Change a configuration value

`gdb -p` stops all threads of the process. A value that you write to memory skips validation, can leave related state inconsistent, and is lost at the next restart.
Look for a configuration file, an admin API, a reload signal, or a runtime tool of the vendor.
If only a restart applies the value, put the restart in the trade-offs column.
