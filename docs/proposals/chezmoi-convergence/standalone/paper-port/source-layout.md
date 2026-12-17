---
title: Source layout and package selection
status: draft
questions: [Q08]
---

# Source layout and package selection

The [current skill deployment guide](https://github.com/mkobit/dotfiles/blob/83e12a8372a86fc557c67e0141b1547365e7407f/src/ai/README.md) puts authored skills and resources under a chezmoi package tree.
The [eval case format](https://github.com/mkobit/dotfiles/blob/83e12a8372a86fc557c67e0141b1547365e7407f/docs/evals/portable-case-format.md) describes separate eval inputs.
Authors should be able to review a skill change and its eval in the same directory without adding a deployment ignore rule.

## Current chezmoi layout proposal

One suggestion puts an eval directory next to the skill directories, under the same `exact_skills` parent:

```text
exact_code-writing/
└── exact_skills/
    ├── exact_mise-writing/
    │   ├── SKILL.md
    │   └── exact_references/
    └── .evals/
        └── mise-writing/
            ├── README.md
            ├── default-project-layout/
            │   ├── case.toml
            │   └── workspace/
            └── task-graph/
                ├── case.toml
                └── workspace/
```

This puts the cases near the skill and gives the eval runner a common place to find them.
It still needs a rule that keeps `.evals/` out of the deployed package. The leading dot is not that rule.
Review any old deployed copy separately. Chezmoi [keeps ignored entries inside an exact directory](https://www.chezmoi.io/reference/target-types/).

## Paper port

Keep the same sibling layout with ordinary source names:

```text
code-writing/skills/
├── mise-writing/
│   ├── SKILL.md
│   └── references/
└── evals/
    └── mise-writing/
        ├── README.md
        ├── default-project-layout/
        └── task-graph/
```

The package rule selects `mise-writing/` and its runtime files. The eval runner finds its cases under `evals/mise-writing/`.
If authors prefer to put the cases inside the skill directory, the same package selection can leave them out.
Neither layout needs a reserved directory name.
In both layouts, stage the [rendered package](render-before-apply.md) before running the evals.

The smaller example below puts evals inside a skill directory to test that the two layouts behave the same.

```text
skills/example-skill/
  SKILL.md
  references/format.md
  evals/handle-empty-input/case.toml
  tests/check_examples.py
  author-notes.md
```

In the trial syntax, select the files the installed skill needs:

```python
place(
    name = "example-skill",
    source = tree(
        "skills/example-skill",
        include = ["SKILL.md", "references/format.md"],
    ),
    dest = ".local/share/example-agent/skills/example-skill",
)
```

The planned package contains `SKILL.md` and `references/format.md`.
The author can add an eval, a test, or a note without changing the package.
The eval runner reads the case beside the source. For a templated skill, it must first stage the [rendered package](render-before-apply.md).
If the skill refers to an omitted runtime file, a package check can report the missing path before an eval or deploy.

For larger packages, compare named files, a bounded pattern such as `references/**`, and a dedicated runtime subtree with evals beside it.
A new file under a selected pattern enters the package. The preview must show that change.
Use patterns only where the author intends new files to ship by default.
Copy a whole tree only when the rule deliberately selects it. Do not infer a package from directory location.

Keep source selection and target pruning separate.
If an older version deployed an eval file, the plan can remove that copy if the rule still owns it.
If the tool has no ownership record, use the [exact directory and adoption rules](exact-directories.md).
An excluded source file does not give the tool permission to remove an unmanaged live file.

## General requirement

Source layout serves the people editing a component. Package layout serves the program that uses it.
The rule must show how one maps to the other.
Use the same paper check for a shell config beside a syntax test, an editor extension beside test fixtures, and a template beside its input examples.
Adding a source file outside the selected paths must leave the output unchanged.
Adding a runtime file must appear in the package preview before apply.
