# AI skill deployment

Use the [deployment guide](README.md) for source paths, catalog fields, host routing, and removal.
Use `agent-workflows:write-dotfiles-skill` for authored skill placement and checks.
Keep the `cursor` host ID and `~/.cursor/` paths for Grok Build compatibility.

Review upstream assets at the pinned revision and keep their files unchanged.
Keep generation, download, and host registration separate: templates generate manifests, externals download assets, and the after-apply bridge registers them without rewriting package files.
Keep `src/python/skill_filter` free of third-party dependencies; it runs with system Python before uv or Mise is available.
