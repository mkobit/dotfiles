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


def archive_url(data: dict[str, Any], plugin: dict[str, Any]) -> str:
    host = plugin.get("host", "github")
    template = data["ai"]["skills"]["hosts"].get(host, {}).get("url_format")
    if host == "github":
        template = data.get("github_archives", {}).get("tar_gz_url_format", template)
    if not template:
        raise SystemExit(f"ai-locks: no archive URL format for host {host!r}")
    return template.replace("{repo}", plugin["repo"]).replace("{ref}", plugin["ref"])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("lock", "check"))
    parser.add_argument("--source", type=Path, default=ROOT / "src/chezmoi", help="chezmoi source directory")
    args = parser.parse_args()
    data = read_data(args.source)
    plugins = data["ai"]["plugins"]
    with tempfile.TemporaryDirectory(prefix="ai-locks.") as scratch:
        for name, plugin in plugins.items():
            # Retired sources and other kinds have no lock. The compiler validates the remaining keys.
            if plugin.get("retired") or plugin.get("kind", "plugins") != "plugins":
                continue
            url = archive_url(data, plugin)
            if not url.startswith("https://"):
                raise SystemExit(f"ai-locks: {name} does not use https: {url}")
            with urllib.request.urlopen(url, timeout=60) as response:  # noqa: S310 - the scheme is checked
                (Path(scratch) / f"{name}.tar.gz").write_bytes(response.read())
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
