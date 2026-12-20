"""Measure and prune the chezmoi download cache on a CI runner."""

import os
import re
import stat
import sys
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path

UNREAD = 0  # Set access time to the epoch without changing modification time.
HTTP_MAX_AGE = 5 * 24 * 60 * 60
EXTERNAL_KEY = re.compile(r"[0-9a-f]{64}")


def archives(cache: Path) -> Iterator[tuple[Path, os.stat_result]]:
    external = cache / "external"
    if external.is_dir() and not external.is_symlink():
        for path in external.iterdir():
            if EXTERNAL_KEY.fullmatch(path.name):
                info = path.lstat()
                if stat.S_ISREG(info.st_mode):
                    yield path, info


def can_track_reads(cache: Path) -> bool:
    with tempfile.NamedTemporaryFile(dir=cache) as probe:
        probe.write(b"probe")
        probe.flush()
        path = Path(probe.name)
        mtime = path.stat().st_mtime_ns
        os.utime(path, ns=(UNREAD, mtime))
        if path.stat().st_atime_ns != UNREAD:
            return False
        path.read_bytes()
        info = path.stat()
        return info.st_atime_ns > UNREAD and info.st_mtime_ns == mtime


def prepare(cache: Path, marker: Path) -> None:
    marker.unlink(missing_ok=True)
    cache.mkdir(parents=True, exist_ok=True)
    if can_track_reads(cache):
        for path, info in archives(cache):
            if info.st_mtime_ns > UNREAD:
                os.utime(path, ns=(UNREAD, info.st_mtime_ns), follow_symlinks=False)
        marker.touch()


def old_http_responses(cache: Path, cutoff: float, remove: bool) -> tuple[int, int]:
    http_cache = cache / "httpcache"
    if not http_cache.is_dir() or http_cache.is_symlink():
        return 0, 0
    count = size = 0
    # Some encoded response paths exceed the OS path limit. Use directory
    # descriptors, and age response files individually.
    fd = os.open(cache, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for _, _, names, directory in os.fwalk("httpcache", dir_fd=fd):
            for name in names:
                info = os.stat(name, dir_fd=directory, follow_symlinks=False)
                if stat.S_ISREG(info.st_mode) and info.st_mtime < cutoff:
                    if remove:
                        os.unlink(name, dir_fd=directory)
                    count += 1
                    size += info.st_size
    finally:
        os.close(fd)
    return count, size


def finish(cache: Path, marker: Path, remove: bool) -> None:
    lines = []
    if marker.is_file() and can_track_reads(cache):
        count = size = kept = 0
        for path, info in archives(cache):
            if info.st_atime_ns == UNREAD < info.st_mtime_ns:
                if remove:
                    path.unlink()
                count += 1
                size += info.st_size
            else:
                kept += info.st_size
        lines.append(f"- External archives: {kept / 2**20:.1f} MiB kept, {count} unused ({size / 2**20:.1f} MiB).")
    else:
        lines.append("- External archives: read tracking unavailable; all kept.")
    count, size = old_http_responses(cache, time.time() - HTTP_MAX_AGE, remove)
    lines.append(f"- HTTP responses older than five days: {count} ({size / 2**20:.1f} MiB).")
    title = "Chezmoi cache pruned" if remove else "Chezmoi cache prune preview"
    with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a") as summary:
        summary.write(f"### {title}\n\n" + "\n".join(lines) + "\n")


def main() -> None:
    cache = Path(os.environ["CHEZMOI_CACHE_DIR"])
    marker = Path(os.environ["RUNNER_TEMP"]) / "chezmoi-cache-read-tracking"
    mode = sys.argv[1]
    if mode == "prepare":
        prepare(cache, marker)
    elif mode in {"preview", "prune"}:
        finish(cache, marker, mode == "prune")
    else:
        raise SystemExit("Expected prepare, preview, or prune")


if __name__ == "__main__":
    try:
        main()
    except OSError:
        # Cache paths can contain signed URLs. Keep them out of CI logs.
        raise SystemExit("Could not complete chezmoi cache maintenance") from None
