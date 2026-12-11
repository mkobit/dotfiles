# AI skill deployment

Use the [deployment guide](README.md) for source paths, catalog fields, host routing, and removal. Check it before changing a host ID or install path.
Use the [authored plugin skill rules](../chezmoi/dot_local/share/agent-plugins/marketplace/exact_plugins/AGENTS.md) for skill placement, metadata, and checks.

Review upstream assets at the pinned revision and keep their files unchanged.
Keep generation, download, and host registration separate: templates generate manifests, externals download assets, and the after-apply bridge registers them without rewriting package files.
Keep `src/python/skill_filter` free of third-party dependencies; it runs with system Python before uv or Mise is available.
