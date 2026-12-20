# Personal dotfiles

Open a worktree in `.worktrees/` for a feature branch.
Make all changes in that worktree.
Submit a PR.
Remove the worktree after the PR merges or you abandon the work.
Do not commit or push directly to `main`.
For an overlay checkout, follow the overlay's apply policy.

Edit `src/chezmoi/`, which owns the deployed files, including agent configuration.
Keep `chezmoi apply` idempotent in both interactive and non-interactive sessions.
Read the [chezmoi constraints](src/chezmoi/AGENTS.md) for templates, downloads, and approval policy and the [AI deployment guide](src/ai/AGENTS.md) for skills and plugins.
Use `agent-workflows:write-agent-context` when editing agent guidance.

Keep machine-specific values in overlays.
If local package restrictions block locked Python tools, use the [local Python checks](docs/chezmoi-authoring.md#local-python-checks) without changing `uv.lock`.
