---
title: Render before apply
status: draft
questions: [Q09]
---

# Render before apply

A templated skill needs a render before an eval can test what an agent will read.
The eval case stays beside the source. The eval runner takes the generated skill directory as its package input.
The [current eval guide](https://github.com/mkobit/dotfiles/blob/83e12a8372a86fc557c67e0141b1547365e7407f/docs/evals/run-skill-eval.md) describes evaluation. This proposal gives the eval runner a package from the deployment renderer.

## Paper example

| Step | Input | Result |
| --- | --- | --- |
| Resolve | Select the skill and the `workstation` profile. | Determine the package files and the template inputs. |
| Output | Render the selected package to a new directory. | Write the final `SKILL.md`, runtime references, and a separate manifest. |
| Verify | Pass the generated package path and the source eval case to the eval runner. | Check runtime links and grade the behavior of the rendered skill. |
| Apply later | Use the same resolved inputs or verify that the new plan produces the same package digest. | Identify whether the eval result still applies to the planned package. |

The package output contains the files the agent would receive. It does not contain the eval cases or author notes.
A missing template input makes the package unresolved. Do not pass a partial package to the eval runner.
Run the same case for a `build` profile with a different template value. Verify that the rendered skill reflects that profile.
An eval wrapper could call the output step. It should use the deployment renderer rather than copy its template rules.

## Output contract to review

- Write to a caller-selected staging directory. Do not apply to the configured destination, perform removals, or run deployment actions.
- Use the same selection and rendering as apply. Record source revisions, relevant input identities, and a digest of the package. Keep the manifest outside the package.
- Use a fixture for files that an `edit` reads. Report that the generated edit depends on the supplied file and record its digest.
- If an external or a secret is required, show the missing input or require an explicit way to supply it. Do not silently substitute a redacted value and call the result equivalent.
- When staging inputs are synthetic, identify them as such. Compare the result only with plans that use equivalent inputs.

## Evidence from a schema change

Two checks found or excluded problems in the AI catalog work ([#1490](https://github.com/mkobit/dotfiles/pull/1490), [#1494](https://github.com/mkobit/dotfiles/pull/1494)) that fixture tests did not cover:

- **Compare two renders.** The old and the new schema, with the same pinned archives, had to build identical trees. This separated the schema change from an unrelated skill edit in the same plan.
- **Plan against the real home without writes.** This stopped on a rendered config that was older than its template. A fixture home always has a new config.

Try a command that compares the packages of two source revisions for one profile.

The exact command names and the manifest format remain open.
