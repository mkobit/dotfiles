---
title: "Provision a catalog tool for one workload"
status: draft
questions: [Q03, Q04, Q10, Q13, Q21]
---

# Provision a catalog tool for one workload

In [PR #1374](https://github.com/mkobit/dotfiles/pull/1374/changes), the [CI installer](https://github.com/mkobit/dotfiles/blob/f0685264d982a25b10e667d1ee30d963fa5d85d9/.github/scripts/install-catalog-binary.py) reads the same [Hadolint catalog entry](https://github.com/mkobit/dotfiles/blob/f0685264d982a25b10e667d1ee30d963fa5d85d9/src/chezmoi/.chezmoidata/bin/hadolint.toml) as chezmoi. CI selects the release for its runner OS and CPU, checks the digest, and stages it under the runner's temporary directory. The lint task then runs Hadolint on the Dockerfile. A local dotfiles profile can choose to install the binary in its own managed destination. The two uses share the pin and platform selection, but have different lifetimes and owners.

## Configuration and invocation

[Bazel configurable attributes](https://bazel.build/docs/configurable-attributes) use build settings and platform constraints to select dependencies. [Bazel rc files](https://bazel.build/run/bazelrc) provide named flag bundles. [Buck2 configurations](https://buck2.build/docs/concepts/configurations/) distinguish target platforms and configuration modifiers, and [Buck2 configuration files](https://buck2.build/docs/concepts/buckconfig/) can group options in config or flag files. For `run`, [Bazel](https://bazel.build/docs/user-manual#run) and [Buck2](https://buck2.build/docs/users/commands/run/) use `--` to separate arguments to the program from arguments to the build tool.

Try the same split in the paper port:

| Choice | Example | Effect |
| --- | --- | --- |
| Select the workload | Choose the image lint check in CI, or opt in to a workstation install. | Select the tool as a declared prerequisite of the check, or select its persistent placement. Neither choice activates the other. |
| Resolve the binary variant | The tool runs on a Linux arm64 runner. | Use the Linux arm64 pin even if the image under review targets another architecture. If rendering for a different machine, use that machine's declared platform for its persistent install. |
| Choose where the copy lives | Stage a tool for one check, or place a managed executable in the destination. | Give the staged copy the lifetime of the check or its tool cache. A managed placement has a recorded owner and can be retired. |
| Run the check | Pass `--failure-threshold warning` to Hadolint. | Change this invocation. Keep the same tool pin and placement plan. If a check result is cached, include these arguments in its result key. |

A possible command shape is `dotfiles run //checks:image-lint --profile=ci -- --failure-threshold warning`. The syntax is illustrative. The part before `--` selects and configures the workload. The part after it cannot change the selected artifact. A version pin or deployment destination belongs in the plan, even if the command line supplies it.

## Trial rules

Try one catalog entry with two consumers. The entry and lock declare releases by OS and CPU. The references below resolve the same logical artifact in different platform contexts:

```starlark
action(
    name="image-lint",
    provider="command",
    tool=external("hadolint", platform=execution.platform),
    inputs={
        "dockerfile": "images/shared/Dockerfile",
        "config": "lint/hadolint.yaml",
    },
)

place(
    name="workstation-hadolint",
    source=external("hadolint", platform=destination.platform),
    dest=".local/bin/hadolint",
    mode="0755",
)
```

These names and fields are provisional. The action provider receives a staged executable, the declared input files, and the invocation arguments. It invokes the staged path directly. The action has no dependency on `workstation-hadolint`; that placement is a separate node selected by a workstation profile. The catalog itself does not add either node to the selected plan.

For a Linux arm64 executor checking a Dockerfile for a Linux amd64 image, the check plan names the Linux arm64 Hadolint pin. A workstation plan for macOS arm64 names the macOS arm64 pin and a managed destination. If both consumers resolve to the same digest, they can reuse verified cached bytes. That reuse does not transfer ownership of the cache entry to the live placement.

## Paper journey

| What the operator does | What the plan or run reports |
| --- | --- |
| Render a regular shell configuration. | The catalog entry is available. No Hadolint fetch or placement is selected. |
| Select image lint on a CI runner that can use the artifact cache. | Show the pinned runner variant and staged executable as prerequisites. Do not add a home directory placement. |
| Repeat offline without the selected variant. | Name the missing pin or missing cached bytes, as applicable. Do not substitute a different variant or run the check. |
| Change only a flag passed after `--`. | Keep the same planned tool and bytes. Run the check with the new arguments. |
| Select an explicit workstation install. | Show the workstation variant, managed path, executable mode, and owner. This request works without running the lint check. |

The CI script shows the cost of sharing only catalog data: it repeats part of the resolution that the local external template already does. A single resolver should be able to return the selected digest and executable source to either consumer. Compare this with consuming a pinned Hadolint container image, which stages no binary on the runner but has its own image pin. The [BuildKit check](https://docs.docker.com/build/checks/) remains a separate check with its own rules.

Compare tool staging scoped to a selected workload with a profile that explicitly lists every tool. Selecting the check can authorize its declared staging prerequisites if the execution policy permits them. It must not silently select a persistent install or an unrelated action. See [Q21](../questions/q21.md).
