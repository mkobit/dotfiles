"""Command-line entry point."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Sequence

from ai_content.catalog import HOSTS, parse_catalog
from ai_content.compiler import compile_catalog
from ai_content.installer import install
from ai_content.migrate import reject_old_keys
from ai_content.publish import publish
from ai_content.tree import ContentError


def _parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="ai-content", description="Build AI tool content from pinned and authored sources."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    build = commands.add_parser("build", help="write one tree for each host and marketplace")
    apply = commands.add_parser("apply", help="build, then make each host hold the declared content")
    plan = commands.add_parser("plan", help="print what apply changes, and change nothing")
    for command in (build, apply, plan):
        command.add_argument("--catalog", required=True, help="JSON file with the merged ai table, or - for stdin")
        command.add_argument(
            "--sources", required=True, type=Path, help="directory with one extracted <source>/ folder"
        )
        command.add_argument(
            "--authored", required=True, type=Path, help="directory with <marketplace>/<plugin> authored sources"
        )
        command.add_argument("--output", required=True, type=Path, help="directory for the <host>/<marketplace> trees")
    for command in (apply, plan):
        command.add_argument("--home", required=True, type=Path, help="home directory that the hosts use")
        command.add_argument("--refresh", action="store_true", help="update the marketplaces that hosts download")
        command.add_argument("--skip-host", action="append", choices=HOSTS, default=[], help="do not change a host")
    return parser.parse_args(argv)


def _refresh_requested(arguments: str) -> bool:
    """Return True for ``chezmoi -R`` or ``--refresh-externals[=always]``. chezmoi gives scripts its command line."""
    for token in arguments.split()[1:]:
        if token == "--":
            break
        flag, _, value = token.partition("=")
        short = flag.startswith("-") and not flag.startswith("--") and flag.endswith("R")
        if flag == "--refresh-externals" or short:
            return value in ("", "always")
    return False


def _run(args: argparse.Namespace) -> bool:
    text = sys.stdin.read() if args.catalog == "-" else Path(args.catalog).read_text(encoding="utf-8")
    value = json.loads(text)
    reject_old_keys(value)
    catalog = parse_catalog(value)
    build = compile_catalog(catalog, args.sources, args.authored)
    output = args.output.absolute()
    if args.command == "build":
        for package in build.packages:
            publish(package.tree, output, f"{package.host}/{package.marketplace}")
        return True
    return install(
        build,
        catalog,
        home=args.home.absolute(),
        output=output,
        dry_run=args.command == "plan",
        refresh=args.refresh or _refresh_requested(os.environ.get("CHEZMOI_ARGS", "")),
        skip_hosts=args.skip_host,
    )


def main(argv: Sequence[str] | None = None) -> int:
    """Run one command. Return 1 for an error."""
    args = _parse_args(argv)
    try:
        return 0 if _run(args) else 1
    except (ContentError, OSError, ValueError) as error:
        print(f"ai-content: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
