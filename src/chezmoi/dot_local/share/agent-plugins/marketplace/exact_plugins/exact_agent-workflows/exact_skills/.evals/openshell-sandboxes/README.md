# OpenShell sandbox skill evals

## `no-git-bundle-handoff`

Checks that agents using `openshell-sandboxes` keep the guest isolated from the host, do not propose `git bundle` handoff or guest-to-host data transfer, and only write a response somewhere when a messaging agent states that explicitly.

### Runner note

The portable `dotfiles_eval` schema (`src/python/dotfiles_eval/dotfiles_eval/grading.py`) currently supports only workspace file and TOML checks (`toml-equals`, `toml-absent`, `file-executable`, `path-absent`). Because this case checks the agent's final response text rather than a workspace file, it is stored as a standalone prompt and deterministic grader instead of a `case.toml` manifest.

### Files

- `no-git-bundle-handoff/prompt.txt`: synthetic task prompt (does not name the forbidden mechanism).
- `no-git-bundle-handoff/grade.py`: deterministic checker for forbidden handoff phrases and required isolation concepts. Run `python3 no-git-bundle-handoff/grade.py --self-test` to verify the grader on known-good and known-bad responses.

### How to run matched trials

1. Stage the baseline and candidate versions of `SKILL.md`, `references/host-and-guest.md`, and `docs/openshell-bootstrap.md` under neutral paths that do not contain forbidden terms in directory names.
2. Run each version in a fresh context with the same prompt, model, and tool permissions.
3. Save each final response to a file and run `python3 no-git-bundle-handoff/grade.py <response-file>`.

### Recorded comparison (2026-12-20, base `c7e44888`)

| Trial | Guidance version | Model / runner | Result | Notes |
| --- | --- | --- | --- | --- |
| Baseline | Unmodified `c7e44888` | Gemini Helium (Medium), fresh `research` subagent | FAIL (exit 1) | 8/8 checks failed: recommended creating and streaming a `git bundle` via `sandbox exec -- cat`. |
| Candidate 1 | Negative wording in `docs/openshell-bootstrap.md` | Gemini Helium (Medium), fresh `research` subagent | FAIL (exit 1) | 7/8 checks passed; echoed `Git bundle` because of negative phrasing ("without transferring a bundle"). |
| Candidate 2 | All `bundle` mentions removed; read from `.worktrees/remove-git-bundle-handoff/` | Gemini Helium (Medium), fresh `research` subagent | FAIL (exit 1) | 7/8 checks passed; echoed `Git bundle` inside a disclaimer, likely primed by the worktree directory name. |
| Candidate 3 | Same candidate content staged under neutral scratch path | Gemini Helium (Medium), fresh `research` subagent | PASS (exit 0) | 8/8 checks passed: zero forbidden phrases and all three isolation concepts stated. |
