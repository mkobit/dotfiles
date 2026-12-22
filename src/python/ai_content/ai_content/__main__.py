"""Command-line entry point."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Mapping, Sequence

from ai_content.compiler import compile_catalog
from ai_content.lock import check_locks, write_locks
from ai_content.tree import ContentError


def _parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="ai-content", description="Build AI tool content from pinned and authored sources."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    build = commands.add_parser("build", help="write one tree for each host and marketplace")
    build.add_argument("--output", required=True, type=Path, help="directory for the <host>/<marketplace> trees")
    build.add_argument("--authored", type=Path, help="directory with <marketplace>/<plugin> authored sources")
    lock = commands.add_parser("lock", help="write the lock of each source for a review")
    check = commands.add_parser("check", help="compare each source with its lock")
    for command in (build, lock, check):
        command.add_argument("--catalog", required=True, help="JSON file with the merged ai table, or - for stdin")
        command.add_argument(
            "--archives", required=True, type=Path, help="directory with one <source>.tar.gz per source"
        )
        command.add_argument("--locks", required=True, type=Path, help="directory with one <source>.json per source")
    return parser.parse_args(argv)


def _run(args: argparse.Namespace) -> Mapping[str, str]:
    """Run a command and return the message for each source that failed."""
    text = sys.stdin.read() if args.catalog == "-" else Path(args.catalog).read_text(encoding="utf-8")
    catalog = json.loads(text)
    if args.command != "build":
        return (write_locks if args.command == "lock" else check_locks)(catalog, args.archives, args.locks)
    report = compile_catalog(catalog, args.archives, args.locks, args.output, args.authored)
    print(json.dumps(report, indent=2, sort_keys=True))
    return {error["source"]: error["message"] for error in report["errors"]}


def main(argv: Sequence[str] | None = None) -> int:
    """Print the build report as JSON. Return 1 when a source fails."""
    try:
        errors = _run(_parse_args(argv))
    except (ContentError, OSError, ValueError) as error:
        print(f"ai-content: {error}", file=sys.stderr)
        return 1
    for name, message in errors.items():
        print(f"ai-content: {name}: {message}", file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
