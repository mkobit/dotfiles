# Permissions

The central command policy owns SBX grants. These skills do not use `allowed-tools`.
Claude Code and AGY use the shared command catalog; Codex uses the generated SBX rules.
Use `sbx help env exec` for help because execution approval rules also match `sbx env exec --help`.
Where supported, request only the narrow command scope needed for the assigned environment. Do not grant the whole `sbx` prefix.

Guest bypass flags apply only to the guest coding process. They do not grant host access or expand task authority.
With `workspace.clone: false`, guest writes modify the host checkout.
Diagnostic upload, credential changes, unrelated removal, and publication need separate authority.

For socket, network, or state access failures, follow the platform escalation policy and retry before diagnosing authentication. See [authentication](authentication.md).
