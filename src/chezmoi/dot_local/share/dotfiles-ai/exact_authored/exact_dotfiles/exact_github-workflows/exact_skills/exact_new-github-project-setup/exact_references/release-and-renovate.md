# Release Please, CalVer, and Renovate alignment

Use these conventions to keep versioning, releases, and dependency updates predictable and safe.

## CalVer conventions

- Default to unprefixed UTC CalVer tags (for example `2026.11.5`, matching `YYYY.M.PATCH`) for new repositories that publish releases.
- Use SemVer only when an ecosystem, plugin host, or downstream contract requires it. Document the reason in the repository `README.md`.
- Keep tag prefixes consistent with the versioning scheme (`include-v-in-tag: false` for unprefixed CalVer; `include-v-in-tag: true` only when SemVer consumers expect a `v` prefix).

## Release Please configuration

Release Please tracks the current version in `.release-please-manifest.json` and reads its configuration from `release-please-config.json`.

Baseline `.release-please-manifest.json`:

```json
{
  ".": "2026.11.0"
}
```

Baseline `release-please-config.json` for a CalVer repository:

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

Release Please rules:

- Set `draft: true` so a maintainer reviews the release draft before publishing.
- Set `force-tag-creation: true` when you want Release Please to keep release tags aligned with the published commit.
- List every versioned manifest file (such as `package.json`, `manifest.json`, or `plugin.json`) in `extra-files` so versions stay synchronized.
- Use conventional commit types in commit messages and PR titles (`feat:`, `fix:`, `perf:`, `deps:`, `docs:`, `chore:`, `ci:`, `build:`, `test:`, `refactor:`, `revert:`) matching `changelog-sections`.
- Store the Release Please token in a `main`-only GitHub Environment (never as a repository-level secret). Prefer a scoped GitHub App token when available.
- Keep `release-please.yml` top-level `permissions:` minimal and never rely on a write-capable default `GITHUB_TOKEN`.
- Never merge `release-please` PRs (`release-please--branches--main` / `chore(main): release ...`) or publish a release without explicit maintainer approval.

## Renovate alignment

- Give each dependency exactly one updater. Let Renovate update package dependencies and pinned binaries, and let Dependabot update GitHub Actions together with `.github/workflows/actions.lock`.
- Give the Renovate App no `workflows` write permission and no ruleset bypass actor.
- Apply a release cooldown (for example, `minimumReleaseAge: "21d"` by default; shorter only for explicitly documented fast-moving tools kept manual).
- Do not run post-upgrade commands with write tokens in the same job that handles untrusted downloaded files.
- Keep `automerge` off until required status checks are enforced on `main`, manual packages are separated from auto-merge groups, and a scope guard runs from the trusted base branch.
- Do not enable auto-merge on repositories where the GitHub plan cannot enforce required checks.
- Do not auto-merge GitHub Actions, Docker images, Renovate config, major updates, AI skills/plugins, or agent CLIs.
