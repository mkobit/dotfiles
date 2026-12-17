"""Prune uv's cache and optionally clear chezmoi's download caches."""

import json
import os
import shutil
import subprocess
from pathlib import Path


def size_on_disk(path: Path) -> int:
    # Use relative lookups for HTTP cache names longer than PATH_MAX.
    return sum(
        os.stat(name, dir_fd=directory, follow_symlinks=False).st_blocks * 512
        for _, _, files, directory in os.fwalk(path)
        for name in files
    )


def main() -> None:
    clear_chezmoi = os.environ.get("CLEAR_CHEZMOI") == "true"
    config = subprocess.check_output(["chezmoi", "dump-config", "--format=json"])
    cache_root = Path(json.loads(config)["cacheDir"])
    if not cache_root.is_absolute():
        raise SystemExit("Chezmoi must use an absolute cache directory.")

    caches = [cache_root / name for name in ("external", "httpcache")]
    for cache in caches:
        if cache.is_symlink() or (cache.exists() and not cache.is_dir()):
            raise SystemExit(f"Expected a cache directory at {cache}.")

    subprocess.run(["uv", "cache", "prune"], check=True)
    for cache in caches:
        if not cache.is_dir():
            continue
        print(f"{cache}: {size_on_disk(cache) / 1024**3:.2f} GiB", flush=True)
        if clear_chezmoi:
            shutil.rmtree(cache)
    if not clear_chezmoi:
        print("Use --clear-chezmoi to clear those downloads.")


if __name__ == "__main__":
    main()
