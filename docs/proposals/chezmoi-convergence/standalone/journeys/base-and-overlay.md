# Change the base on one machine and apply it on another

When I change my base setup, I want to check it for the machine that will use it.
On that machine, I want to see what its overlay changes and verify the result after apply.

I add Watchexec to my base while I work in Windows Subsystem for Linux (WSL).
The target is a macOS arm64 workstation.
I can select that target and preview the base without access to the workstation overlay.
The preview shows the macOS artifact, its public source, and its install path.
A synthetic overlay lets me check how a source override or an exclusion would behave.
The result tells me what I tested. It cannot predict the choices in an overlay I do not have.

On the workstation, I preview the same base revision with its own overlay.
The preview identifies both revisions and shows which layer supplied each choice.
If the overlay refers to an artifact the base revision does not declare, the preview shows the missing reference before apply.

In one case, the overlay disables the install.
I see that the tool is not selected and that this install will not fetch anything.
If an earlier run installed the tool, I see that separately.
In another case, the overlay keeps the install selected and chooses a private artifact host instead of GitHub.
The version, checksum, and install path stay the same.
If the preview does not test whether the host can reach the mirror, it shows the source as unchecked.
If a fetch fails from the required mirror, I see that the install is blocked.

After apply, I can see which selected items match the intended setup and which still need work.
When apply succeeds, a second run with the same inputs shows no work for this install.
The base has no private host name or overlay-specific template switch.

See the [artifact selection case](../paper-port/artifact-selection.md) and
the [execution selection case](../paper-port/execution-selection.md) for the proposed behavior.
