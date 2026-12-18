"""Prune old files from chezmoi's download caches."""

import argparse
import os
import re
import stat
import time
from pathlib import Path


def period_days(period: str) -> int:
    match = re.fullmatch(r"P?([1-9][0-9]*)D", period)
    if match is None:
        msg = "Expected a positive day period, for example P30D or 30D."
        raise argparse.ArgumentTypeError(msg)
    return int(match[1])


def prune(cache: Path, cutoff: int) -> int:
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


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache-dir", type=Path, required=True)
    parser.add_argument("--max-age", type=period_days, required=True)
    args = parser.parse_args()

    cutoff = int(time.time()) - args.max_age * 86_400
    for name in ("external", "httpcache"):
        cache = args.cache_dir / name
        print(f"{cache}: removed {prune(cache, cutoff)} old files")


if __name__ == "__main__":
    main()
