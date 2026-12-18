"""Prune old files from chezmoi's download caches."""

import argparse
import os
import re
import stat
import time
from datetime import timedelta
from pathlib import Path


def _parse_period(period: str) -> timedelta:
    match = re.fullmatch(r"P?([1-9][0-9]*)D", period)
    if match is None:
        msg = "Expected a positive day period, for example P30D or 30D."
        raise argparse.ArgumentTypeError(msg)
    try:
        return timedelta(days=int(match[1]))
    except (OverflowError, ValueError) as exc:
        msg = "Day period is too large."
        raise argparse.ArgumentTypeError(msg) from exc


def _prune(cache: Path, cutoff: float) -> int:
    if cache.is_symlink() or not cache.is_dir():
        return 0

    removed = 0
    # Relative lookups also work for HTTP cache paths longer than PATH_MAX.
    for _, _, files, directory in os.fwalk(cache):
        for name in files:
            entry = os.stat(name, dir_fd=directory, follow_symlinks=False)
            if stat.S_ISREG(entry.st_mode) and entry.st_mtime < cutoff:
                os.unlink(name, dir_fd=directory)
                removed += 1
    return removed


def _main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache-dir", type=Path, required=True)
    parser.add_argument("--max-age", type=_parse_period, required=True)
    args = parser.parse_args()

    cutoff = time.time() - args.max_age.total_seconds()
    for name in ("external", "httpcache"):
        cache = args.cache_dir / name
        print(f"{cache}: removed {_prune(cache, cutoff)} old files")


if __name__ == "__main__":
    _main()
