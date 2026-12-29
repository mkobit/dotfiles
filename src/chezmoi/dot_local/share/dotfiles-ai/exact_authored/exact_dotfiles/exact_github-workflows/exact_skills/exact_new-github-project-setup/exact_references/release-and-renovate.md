# Release Please and Renovate alignment

Use these conventions to keep versioning, releases, and dependency updates predictable and safe.

## CalVer conventions

- Default to unprefixed UTC CalVer tags (for example `2026.11.5`, matching `YYYY.M.PATCH`) for new repositories that publish releases.
- Use SemVer only when an ecosystem, plugin host, or downstream contract requires it. Document the reason in the repository `README.md`.
- Keep tag prefixes consistent with the versioning scheme (`include-v-in-tag: false` for unprefixed CalVer).

## Release Please configuration

Baseline `release-please-config.json` pattern for a CalVer repository:

```json
{
  "$schema": "https://raw.githubusercontent.com/googleapis/release-please/main/schemas/config.json",
  "packages": {
    ".": {
      "release-type": "simple",
      "versioning": "calver",
      "prerelease": true,
      "include-v-in-tag": false,
      "draft": true,
      "force-tag-creation": true,
      "changelog-sections": [
        { "type": "feat", "section": "Features" },
        { "type": "fix", "section": "Bug fixes" },
        { "type": "perf", "section": "Performance improvements" },
        { "type": "deps", "section": "Dependency updates" },
        { "type": "docs", "section": "Documentation" },
        { "type": "chore", "section": "Miscellaneous", "hidden": true },
        { "type": "ci", "section": "CI", "hidden": true },
        { "type": "build", "section": "Infrastructure", "hidden": true },
        { "type": "test", "section": "Tests", "hidden": true },
        { "type": "refactor", "section": "Refactoring", "hidden": true },
        { "type": "revert", "section": "Reverts", "hidden": true }
      ]
    }
  }
}
```

Key rules:

- Set `draft: true` so a maintainer reviews the release before publication.
- Add each versioned manifest file (such as `package.json`, `manifest.json`, or `plugin.json`) to `extra-files` so versions stay synchronized.
- Keep the Release Please token in a `main`-only GitHub Environment (or use a scoped GitHub App when available).
- Do not merge `release-please` PRs or start a release without explicit maintainer approval.
- Use conventional commit types in PR titles that match `changelog-sections`.

## Renovate alignment

- Give each dependency exactly one updater. For example, let Renovate update package dependencies and pinned binaries, and let Dependabot update GitHub Actions together with `actions.lock`.
- Give the Renovate App no `workflows` write permission and no ruleset bypass actor.
- Apply a release cooldown (for example, `minimumReleaseAge: "21d"` by default; shorter only for explicitly documented fast-moving tools kept manual).
- Do not run post-upgrade commands with write tokens in the same job that handles untrusted downloaded files.
- Keep `automerge` off until required status checks are enforced on `main`, manual packages are separated from auto-merge groups, and a scope guard runs from the trusted base branch.
- Do not enable auto-merge on repositories where the GitHub plan cannot enforce required checks.
- Do not auto-merge GitHub Actions, Docker images, Renovate config, major updates, AI skills/plugins, or agent CLIs.
