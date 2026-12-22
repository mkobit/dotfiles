"""Command-line entry point."""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any, Mapping, Sequence

from ai_content.catalog import HOSTS
from ai_content.compiler import compile_catalog
from ai_content.desired import derive
from ai_content.installer import Result, converge, verify
from ai_content.lock import check_locks, write_locks
from ai_content.migrate import reject_old_keys
from ai_content.state import State, state_lock
from ai_content.tree import ContentError, digest


def _parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="ai-content", description="Build AI tool content from pinned and authored sources."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    build = commands.add_parser("build", help="write one tree for each host and marketplace")
    build.add_argument("--output", required=True, type=Path, help="directory for the <host>/<marketplace> trees")
    build.add_argument("--authored", type=Path, help="directory with <marketplace>/<plugin> authored sources")
    apply = commands.add_parser("apply", help="build, then make each host hold the declared content")
    plan = commands.add_parser("plan", help="print what apply changes, and change nothing")
    compare = commands.add_parser("verify", help="compare the records with the files of each host. Read-only")
    for command in (apply, plan, compare):
        command.add_argument("--home", required=True, type=Path, help="home directory that the hosts use")
        command.add_argument("--output", required=True, type=Path, help="directory for the <host>/<marketplace> trees")
    for command in (apply, plan):
        # Without it, apply would remove all authored content.
        command.add_argument(
            "--authored", required=True, type=Path, help="directory with <marketplace>/<plugin> authored sources"
        )
        command.add_argument("--refresh", action="store_true", help="update the marketplaces that hosts download")
        command.add_argument(
            "--skip-host", action="append", choices=HOSTS, default=[], help="do not change a host, and keep its records"
        )
    lock = commands.add_parser("lock", help="write the lock of each source for a review")
    check = commands.add_parser("check", help="compare each source with its lock")
    for command in (build, apply, plan, lock, check):
        command.add_argument("--catalog", required=True, help="JSON file with the merged ai table, or - for stdin")
        command.add_argument(
            "--archives", required=True, type=Path, help="directory with one <source>.tar.gz per source"
        )
        command.add_argument("--locks", required=True, type=Path, help="directory with one <source>.json per source")
    return parser.parse_args(argv)


def _read_catalog(path: str) -> Any:
    return json.loads(sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8"))


def _print(result: Result) -> int:
    for line in result.actions:
        print(line)
    for line in (*result.notes, *result.errors):
        print(f"ai-content: {line}", file=sys.stderr)
    return 1 if result.errors else 0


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


def _install(args: argparse.Namespace, catalog: Any) -> Result:
    reject_old_keys(catalog)
    home, output = args.home.absolute(), args.output.absolute()

    def run(built: Path) -> Result:
        owners = State(home, read_only=True).trees
        report = compile_catalog(catalog, args.archives, args.locks, built, args.authored, owners, args.skip_host)
        return converge(
            derive(catalog, report),
            home=home,
            built=built,
            output=output,
            dry_run=args.command == "plan",
            refresh=args.refresh or _refresh_requested(os.environ.get("CHEZMOI_ARGS", "")),
            skip_hosts=args.skip_host,
        )

    if args.command == "plan":
        with tempfile.TemporaryDirectory(prefix="ai-content-") as built:
            return run(Path(built))
    with state_lock(home):
        return run(output)


def _run(args: argparse.Namespace) -> Mapping[str, str]:
    """Run a command and return the message for each source that failed."""
    catalog = _read_catalog(args.catalog)
    if args.command != "build":
        return (write_locks if args.command == "lock" else check_locks)(catalog, args.archives, args.locks)
    report = compile_catalog(catalog, args.archives, args.locks, args.output, args.authored)
    folders = [
        {"source": item.source, "host": item.host, "path": item.path, "digest": digest(item.tree), "pins": item.pins}
        for item in report["folders"]
    ]
    print(json.dumps({**report, "folders": folders}, indent=2, sort_keys=True))
    return {error["source"]: error["message"] for error in report["errors"]}


def main(argv: Sequence[str] | None = None) -> int:
    """Run one command. Return 1 when a source or an item fails."""
    try:
        args = _parse_args(argv)
        if args.command == "verify":
            return _print(verify(args.home.absolute(), args.output.absolute()))
        if args.command in ("apply", "plan"):
            return _print(_install(args, _read_catalog(args.catalog)))
        errors = _run(args)
    except (ContentError, OSError, ValueError) as error:
        print(f"ai-content: {error}", file=sys.stderr)
        return 1
    for name, message in errors.items():
        print(f"ai-content: {name}: {message}", file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
