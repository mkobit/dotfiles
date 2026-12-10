# Chezmoi configuration

Use `{{ .chezmoi.destDir }}` for targets instead of `$HOME` or `{{ .chezmoi.homeDir }}`; tests and CI can deploy outside the home directory. Use `{{ .chezmoi.sourceDir }}` for undeployed templates and `{{ .chezmoi.workingTree }}` for files outside the source root.
Source shared shell libraries with an absolute source path because the script working directory can vary.
Use `modify_` scripts for externally managed files such as `.gitconfig` and `.zshrc`. Do not replace external binaries.
Render shell credentials to a separate private file with mode `0600`.

Use the `.chezmoiexternals/` directory for binary downloads; chezmoi does not recognize a flat `.chezmoiexternals.toml.tmpl`.
Keep portable capability data in `.chezmoidata/` and host decisions in `.chezmoi.toml.tmpl`; the overlay replaces the init template.
Read `installation_method` with `dig "installation_method" "none" $tool` so missing keys do not install or uninstall tools.
Do not put Markdown in `.chezmoidata/`; chezmoi parses every file as data.

Consuming repositories own their Docker Sandbox kits. See the [OpenShell runbook](../../docs/openshell-bootstrap.md) for OpenShell.
See [authoring details](../../docs/chezmoi-authoring.md) for modify scripts, binary catalogs, and the shared command approval policy.
