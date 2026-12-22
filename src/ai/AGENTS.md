# AI skill deployment

Use the [deployment guide](README.md) for source paths, catalog fields, host routing, and removal. Check it before changing a host ID or install path.
Use the [authored plugin skill rules](../chezmoi/dot_local/share/dotfiles-ai/exact_authored/exact_dotfiles/AGENTS.md) for skill placement, metadata, and checks.

Review upstream assets at the pinned revision and keep their files unchanged.
The [`ai-content`](../python/ai_content/README.md) package generates manifests and changes the hosts, so do not add manifest templates or host commands to chezmoi scripts.
Keep `src/python/ai_content` and `src/python/skill_filter` free of third-party dependencies; they run with system Python before uv or Mise is available.
