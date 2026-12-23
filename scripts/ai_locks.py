"""Download each pinned AI source, then write or check its lock with the ai_content compiler."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import tomllib
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]


def merge(base: dict[str, Any], extra: dict[str, Any]) -> dict[str, Any]:
    """Merge data files as chezmoi does: tables merge, and other values replace."""
    return {
        **base,
        **{
            key: merge(base[key], value) if isinstance(value, dict) and isinstance(base.get(key), dict) else value
            for key, value in extra.items()
        },
    }


def read_data(source: Path) -> dict[str, Any]:
    data: dict[str, Any] = {}
    for path in sorted((source / ".chezmoidata").rglob("*.toml")):
        data = merge(data, tomllib.loads(path.read_text(encoding="utf-8")))
    return data


def archive_url(data: dict[str, Any], name: str, source: dict[str, Any]) -> str:
    host = source.get("host", "github")
    template = source.get("url") or data["ai"].get("archive_hosts", {}).get(host, {}).get("url_format")
    if not template:
        raise SystemExit(f"ai-locks: ai.plugins.{name}: set ai.archive_hosts.{host}.url_format")
    url = template.replace("{repo}", source["repo"]).replace("{ref}", source["ref"])
    if not url.startswith("https://"):
        raise SystemExit(f"ai-locks: {name} does not use https: {url}")
    return url


def download(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=60) as response:  # noqa: S310 - archive_url checks the scheme
        return response.read()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("lock", "check"))
    parser.add_argument("--source", type=Path, default=ROOT / "src/chezmoi", help="chezmoi source directory")
    args = parser.parse_args()
    data = read_data(args.source)
    urls = {name: archive_url(data, name, source) for name, source in data["ai"]["plugins"].items()}
    with tempfile.TemporaryDirectory(prefix="ai-locks.") as scratch:
        # Some sources share one archive.
        with ThreadPoolExecutor(max_workers=4) as pool:
            unique = sorted(set(urls.values()))
            archives = dict(zip(unique, pool.map(download, unique), strict=True))
        for name, url in urls.items():
            (Path(scratch) / f"{name}.tar.gz").write_bytes(archives[url])
        command = [sys.executable, "-B", "-m", "ai_content", args.command, "--catalog", "-", "--archives", scratch]
        return subprocess.run(
            [*command, "--locks", str(args.source / ".ai-lock")],
            input=json.dumps({key: data["ai"][key] for key in ("plugins", "default_hosts") if key in data["ai"]}),
            env={**os.environ, "PYTHONPATH": str(ROOT / "src/python/ai_content")},
            text=True,
            check=False,
        ).returncode


if __name__ == "__main__":
    sys.exit(main())
