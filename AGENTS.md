# Personal dotfiles

Open a worktree in `.worktrees/` for a feature branch.
Make all changes in that worktree.
Submit a PR.
Remove the worktree after the PR merges or you abandon the work.
Do not commit or push directly to `main`.
For an overlay checkout, follow the overlay's apply policy.

Track work in Beads (`bd`), not GitHub issues.
The repository is public, and Beads pushes issues to it, so keep private and machine-specific details out of them.
Automatic pushes are throttled, so run `bd dolt push` after your last issue change.
In a new clone, run `bd bootstrap` once to get the issues.

Edit `src/chezmoi/`, which owns the deployed files, including agent configuration.
Keep `chezmoi apply` idempotent in both interactive and non-interactive sessions.
Read the [chezmoi constraints](src/chezmoi/AGENTS.md) for templates, downloads, and approval policy and the [AI deployment guide](src/ai/AGENTS.md) for skills and plugins.
Use `agent-workflows:write-agent-context` when editing agent guidance.

Keep machine-specific values in overlays.
If local package restrictions block locked Python tools, use the [local Python checks](docs/chezmoi-authoring.md#local-python-checks) without changing `uv.lock`.

When a PR changes or supersedes a design or workflow, update or delete stale docs in the same PR.
Stale docs mislead later work and cause broken links.
Search `src/`, `tests/`, and `docs/` for references before you delete or rename a doc.
