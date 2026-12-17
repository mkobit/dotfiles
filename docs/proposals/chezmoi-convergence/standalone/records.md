# Keep design records in sync

Keep one question or decision per Markdown file. Use stable IDs and filenames such as `questions/q08.md` and `decisions/d05.md`. Keep indexes for navigation. Put the reasoning and expected outcomes in the record or linked paper case.

1. Open a question with one choice and one case that can settle it. Use `id`, `title`, and `status: open` in front matter.
2. Explore options in the linked paper case. Mark examples as draft. Do not mark a recommendation accepted because it appears in an example.
3. When a choice is agreed, add a decision with `status: accepted`. Explain the reason and state what remains open. Link affected questions and the evidence.
4. Resolve a question only when the choice answers it. Set its status to `resolved` and link the decision. An accepted requirement can leave its syntax question open.
5. If a decision changes, create a new decision with `supersedes: Dxx`. Mark the earlier decision `superseded` and link to the new one. Keep the earlier reasoning.
6. Update affected paper examples with the same change. If an example stays unresolved, link the open question and label its syntax provisional.

Use front matter for record status and links by ID. Use Markdown for reasons, examples, and links for readers. Prefer one accepted decision for each rule. Link to it from other files.

On review, check that IDs are unique, local links resolve, question statuses agree with the linked decisions, and supersession links agree in both directions. Confirm that each accepted change updates its affected examples. A metadata checker can catch broken links and orphan IDs. A reviewer still has to compare the meaning of the examples with the decision.
