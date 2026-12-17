# Chezmoi authoring reference

## Modify scripts

Use a native `chezmoi:modify-template` by default. Put `{{- /* chezmoi:modify-template */ -}}` first, omit the `.tmpl` suffix, and clear the executable bit. Otherwise chezmoi can skip native dispatch, omit `.chezmoi.stdin`, or write the rendered source as target content.
Guard empty `.chezmoi.stdin` for new targets.
`toPrettyJson` sorts keys and returns a final newline; template trim markers cannot remove a newline inside the value. Use `trimSuffix "\n"` if needed.
Use a legacy script when a live writer's key order must stay intact to avoid a full-file diff on each apply.
For shell fragments, follow the existing `BEGIN` and `END` markers so the script can replace its own block.

## Binary catalog

Put portable download metadata in `.chezmoidata/bin/`. The BOM in `.chezmoi.toml.tmpl` selects a source and activation method for each host.
Use a dedicated `.chezmoiexternals/` entry for tools that extract a directory tree instead of a single binary.

## Retire externals

Removing an external declaration stops chezmoi from managing its target. The installed file or directory can remain.
To remove it, add the retired target to [`.chezmoiremove`](https://www.chezmoi.io/reference/special-files/chezmoiremove/) and check the removal with `chezmoi diff` before applying.
Check that no active declaration still uses the path. For a directory, check its contents before you add the removal.
An [exact archive](https://www.chezmoi.io/reference/special-files/chezmoiexternal-format/) can remove obsolete members while the declaration still manages the directory.
Target removal does not prune cached downloads.

## Command approval policy

Shared command catalog for Claude Code and Antigravity allow, prompt, and deny rules.
Codex SBX rules use a separate renderer in `dot_codex/rules/dotfiles-sbx.rules.tmpl`. This catalog does not set Cursor or Pi approvals.
Documented here rather than inside `.chezmoidata/ai/command_policy/` itself: chezmoi parses every file under `.chezmoidata/` as a data source, so a `.md` file there breaks every template reading chezmoi data with an "unknown format" error.

- One file per domain under `.chezmoidata/ai/command_policy/*.toml` (e.g. `git.toml`, `beads.toml`); every file contributes keys to `[ai.command_policy.commands]` or host-gated `[ai.command_policy.host_commands.<feature>]` (e.g. `openshell.toml`, merged only when `local.bin.<feature>.installation_method` is not `"none"`).
- Key: a literal, complete command head, e.g. `"git commit"`, `"bd"`.
  Value: `"allow"`, `"ask"`, `"prompt"`, or `"deny"`.
- `"ask"` (or simply omitting the command) renders nowhere in either tool.
  Absence from a tool's allow/deny rules is what falls back to its normal per-use prompt.
  Most entries should be omitted rather than explicitly written as `"ask"`.
- `"prompt"` renders an explicit native `permissions.ask` rule.
  Use it when an execution head must require approval even with a broader live allow.
- Rendered by `dot_claude/modify_settings.json` → Claude Code's `permissions.allow`/`.ask`/`.deny`, `Bash(<command>:*)` syntax.
  Rendered by `dot_gemini/antigravity-cli/modify_settings.json` → Antigravity's `permissions.allow`/`.ask`/`.deny`, literal `command(<command>)` token syntax.
  Exact retired grants retain their old syntax for migration.
  Prefix/wildcard matching is entirely a renderer concern — the schema only ever stores complete, literal commands.
- Both tools merge computed command grants, configured ensure entries, and surviving live allow entries.
  Configured remove entries exclude matching allow entries.
  Both renderers retain live and configured asks and denials.
  Native precedence is deny, then ask, then allow; a broad live allow does not override an explicit ask.
  Force or bypass modes can disable confirmation; rendered settings alone do not prove runtime enforcement.
  Retired command metadata removes only matching legacy live allow entries unless an overlay disables retirement or explicitly re-grants the command.
- SBX grants allow all later arguments: removal prefixes also permit bulk and force flags.
  Use named removal and `--skip-host-commands` for pilot environment operations unless setup explicitly requires host commands.
  No broad `sbx` grant is generated.
- New command = new key, in a new or existing domain file.
  An overlay adds a command by adding a key, or changes an existing one's mode by overriding the same key (e.g. `"git rebase" = "ask"`) — plain chezmoi dict merge, no add/remove/enabled machinery needed (scalars override cleanly on collision; only chezmoi list values have the wholesale-replace problem).
- Why `git push`/`reset`/`clean` are excluded: see the rationale comment block in `git.toml`.
  Reflog-recoverability and remote-write/leak risk are the deciding factors, not "is it a local command."

## Local Python checks

If restrictions block the locked Ruff or ty versions, use permitted versions from the machine's approved index. Configure the index outside this repository.
Set `RUFF_VERSION` and `TY_VERSION` to those versions and run from the repository root:

```sh
uv run --no-project --with "ruff==${RUFF_VERSION}" ruff check .
uv run --no-project --with "ruff==${RUFF_VERSION}" ruff format --check .
uv run --no-project --with "ty==${TY_VERSION}" ty check --python .venv
```

These commands use the project's check settings and dependencies from `.venv`. Report the versions used; CI still uses the frozen lockfile.
