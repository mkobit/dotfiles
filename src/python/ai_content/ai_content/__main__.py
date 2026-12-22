"""Command-line entry point."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

from ai_content.compiler import compile_catalog
from ai_content.tree import ContentError


def _parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="ai-content", description="Build AI tool content from pinned and authored sources."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    build = commands.add_parser("build", help="write one tree for each host and marketplace")
    build.add_argument("--catalog", required=True, help="JSON file with the merged ai table, or - for stdin")
    build.add_argument("--archives", required=True, type=Path, help="directory with one <source>.tar.gz per source")
    build.add_argument("--output", required=True, type=Path, help="directory for the <host>/<marketplace> trees")
    build.add_argument("--authored", type=Path, help="directory with <marketplace>/<plugin> authored sources")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    """Print the build report as JSON. Return 1 when a source fails."""
    args = _parse_args(argv)
    try:
        text = sys.stdin.read() if args.catalog == "-" else Path(args.catalog).read_text(encoding="utf-8")
        report = compile_catalog(json.loads(text), args.archives, args.output, args.authored)
    except (ContentError, OSError, ValueError) as error:
        print(f"ai-content: {error}", file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2, sort_keys=True))
    for error in report["errors"]:
        print(f"ai-content: {error['source']}: {error['message']}", file=sys.stderr)
    return 1 if report["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
