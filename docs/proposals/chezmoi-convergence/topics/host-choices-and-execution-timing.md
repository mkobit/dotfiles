# Host choices and execution timing

Two machines on the same platform can use different package sources, keep different tools, and permit different host actions.
A host choice answers where an action is eligible to run. A trigger answers when it runs.

## Evidence and case

| Operation | Question to answer |
| --- | --- |
| Read | Does source inspection rebuild assembly state or fetch an external? |
| Init | Which settings does the [init template](../../../../src/chezmoi/.chezmoi.toml.tmpl) select for this host? |
| Update | Does the [binary update workflow](../../../../.github/workflows/binary-tool-updates.yml) change a source pin without applying to a host? |
| Apply | What starts the [Python CLI installer](../../../../src/chezmoi/.chezmoiscripts/run_onchange_after_08_install-local-bin-tools.sh.tmpl) or the [plugin bridge](../../../../src/chezmoi/.chezmoiscripts/run_after_agent-plugin-bridge.sh.tmpl)? |
| Use | Does a caller such as the [Zellij layout](../../../../src/chezmoi/dot_config/zellij/layouts/project.kdl.tmpl) start the command only when the user opens it? |

Compare a laptop and two synthetic remote profiles that share a platform but differ in package source and permitted actions.
For one action, record the host input, trigger, planned effect, and observation that would confirm the result.

## Open questions

- Which facts must a preview receive from the host, and which can it read from source?
- How should a preview explain assembly writes or fetches without implying that it ran apply?
- How does a reader distinguish an action that is ineligible, not triggered, or triggered but skipped?
