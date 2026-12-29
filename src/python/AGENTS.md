# Python tools

A new CLI needs `[project.scripts]` in its package, a member in the root uv workspace, a catalog entry in `.chezmoidata/local_bin_tools.toml`, and `installation_method = "dotfiles.uv"` in the init template. The catalog alone does not install it.
To retire or rename a CLI, keep its old key with `installation_method = "uninstall"` and its package name until all machines apply. This removes the uv tool and symlink.

The default environment has only the check tools and `chezmoi-cli`, so that clones and sandboxes start fast.
Use `uv run --frozen --all-packages pytest src/python` for these packages; it installs their dependencies on first use. Unscoped pytest can collect tests that inspect deployed machine state.
Use `pytest-asyncio` for async tests.
