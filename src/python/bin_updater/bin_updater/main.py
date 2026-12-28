import json
from collections.abc import Sequence
from os import environ
from pathlib import Path
from typing import Annotated

import typer

from bin_updater.catalog import NonGitHubReleaseError, ToolCatalog, discover_catalogs, load_catalog
from bin_updater.client import HttpxReleaseClient
from bin_updater.plugins import NAME_PREFIX, PluginPin, load_plugin_pins, update_plugin
from bin_updater.policy import DEFAULT_SOURCE, load_policy
from bin_updater.service import ToolUpdateResult, run_updates

app = typer.Typer(help="Automate chezmoi binary tools upgrades")


def _print_result(result: ToolUpdateResult) -> None:
    if result.error is not None:
        typer.echo(f"Error upgrading {result.tool_name}: {result.error}", err=True)
    elif result.changed:
        typer.echo(f"Upgraded {result.tool_name}: {result.old_version} -> {result.new_version}")
    else:
        typer.echo(f"{result.tool_name} is up to date ({result.old_version})")


@app.command()
def main(
    tool: Annotated[str | None, typer.Option("--tool", "-t", help="Tool name or path to TOML")] = None,
    all_tools: Annotated[bool, typer.Option("--all", "-a", help="Update all binary tools")] = False,
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Simulate updates without writing changes")] = False,
    token: Annotated[str | None, typer.Option("--token", help="GitHub API token")] = None,
    handoff_dir: Annotated[
        Path | None, typer.Option("--handoff-dir", help="Write per-tool handoff artifacts to directory")
    ] = None,
    chezmoi_source: Annotated[
        Path, typer.Option("--chezmoi-source", help="Source for updater policy")
    ] = DEFAULT_SOURCE,
    catalog_dir: Annotated[Path, typer.Option("--catalog-dir", help="Directory containing tool catalogs")] = Path(
        "src/chezmoi/.chezmoidata/bin"
    ),
    plugin_dir: Annotated[
        Path | None, typer.Option("--plugin-dir", help="Directory containing AI plugin pins (default: ../ai/plugins)")
    ] = None,
) -> None:
    """Automate chezmoi binary tools upgrades."""
    if not all_tools and tool is None:
        typer.echo("Error: specify either --tool <name> or --all", err=True)
        raise typer.Exit(code=1)

    auth_token = token or environ.get("GITHUB_TOKEN")

    plugins_path = plugin_dir if plugin_dir is not None else catalog_dir.parent / "ai" / "plugins"
    pins: Sequence[PluginPin] = []
    try:
        policy = load_policy(chezmoi_source)
        if tool is not None and tool.startswith(NAME_PREFIX):
            path = plugins_path / f"{tool.removeprefix(NAME_PREFIX)}.toml"
            if not path.is_file():
                typer.echo(f"Error: Plugin pin file not found: {path}", err=True)
                raise typer.Exit(code=1)
            pins = [pin for pin in load_plugin_pins(plugins_path, policy) if pin.path == path]
            if not pins:
                typer.echo(f"Skipping {tool}: no updatable plugin pin in {path}")
                raise typer.Exit(code=0)
            catalogs: Sequence[ToolCatalog] = []
        elif tool is not None:
            path = Path(tool) if Path(tool).suffix == ".toml" else catalog_dir / f"{tool}.toml"
            if not path.is_file():
                typer.echo(f"Error: Catalog file not found: {path}", err=True)
                raise typer.Exit(code=1)
            try:
                catalogs = [load_catalog(path, policy)]
            except NonGitHubReleaseError as exc:
                typer.echo(f"Skipping {path.stem}: {exc}")
                raise typer.Exit(code=0) from None
        else:
            catalogs = discover_catalogs(catalog_dir, policy)
            pins = load_plugin_pins(plugins_path, policy) if plugins_path.is_dir() else []
    except ValueError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from None

    renovate_tools = set(policy.get("renovate_tools", []))
    for name in sorted({catalog.name for catalog in [*catalogs, *pins]} & renovate_tools):
        typer.echo(f"Skipping {name}: Renovate updates it")
    manual_tools = set(policy.get("manual_tools", []))
    for name in sorted({catalog.name for catalog in catalogs} & manual_tools):
        typer.echo(f"Skipping {name}: update it by hand")
    catalogs = [catalog for catalog in catalogs if catalog.name not in renovate_tools | manual_tools]
    pins = [pin for pin in pins if pin.name not in renovate_tools]

    with HttpxReleaseClient(token=auth_token) as client:
        results = [
            *run_updates(catalogs, client, dry_run=dry_run),
            *(run_updates(pins, client, dry_run=dry_run, update=update_plugin) if pins else []),
        ]
    if handoff_dir is not None:
        _write_handoff_dir(handoff_dir, [*catalogs, *pins], results, dry_run=dry_run)
    for result in results:
        _print_result(result)

    if any(r.error is not None for r in results):
        raise typer.Exit(code=1)


def _write_handoff_dir(
    handoff_dir: Path,
    catalogs: Sequence[ToolCatalog],
    results: Sequence[ToolUpdateResult],
    *,
    dry_run: bool,
) -> None:
    handoff_dir.mkdir(parents=True, exist_ok=True)
    catalog_by_name = {c.name: c for c in catalogs}
    failures: list[str] = []
    for result in results:
        if result.error is not None:
            failures.append(result.tool_name)
        elif result.changed:
            if not dry_run and result.tool_name in catalog_by_name:
                content = catalog_by_name[result.tool_name].path.read_text(encoding="utf-8")
                (handoff_dir / f"{result.tool_name}.toml").write_text(content, encoding="utf-8")
            (handoff_dir / f"{result.tool_name}.json").write_text(
                json.dumps([result.model_dump()], ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
    if failures:
        with (handoff_dir / "failures.txt").open("a", encoding="utf-8") as log:
            for name in failures:
                log.write(f"{name}\n")


if __name__ == "__main__":
    app()
