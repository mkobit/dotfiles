#!/usr/bin/env python3
"""Install a single-file GitHub release binary from the chezmoi binary catalog.

Reuses the version, URL, and SHA-256 data that `chezmoi apply` uses, so CI and local hosts
install the same verified binary.
"""

import hashlib
import platform
import stat
import sys
import tomllib
import urllib.request
from pathlib import Path

CATALOG = Path("src/chezmoi/.chezmoidata/bin")


def main(name: str, install_dir: Path) -> None:
    with (CATALOG / f"{name}.toml").open("rb") as source:
        tool = tomllib.load(source)["bin"][name]
    release = tool["github_releases"]
    if release["external_type"] != "file":
        sys.exit(f"{name}: only external_type = 'file' is supported")
    os_name = {"Linux": "linux", "Darwin": "darwin"}[platform.system()]
    arch = {"x86_64": "amd64", "amd64": "amd64", "arm64": "arm64", "aarch64": "arm64"}[platform.machine().lower()]
    platform_key = f"{os_name}_{arch}"
    version = tool["version"]
    filename = release["filename_format"].format(version=version, target=release["platforms"][platform_key])
    url = release["url_format"].format(
        base="https://github.com",
        repo=release["repo"],
        tag=release["tag_format"].format(version=version),
        filename=filename,
    )
    with urllib.request.urlopen(url, timeout=60) as response:  # noqa: S310
        data = response.read()
    actual = hashlib.sha256(data).hexdigest()
    expected = release["checksums"][platform_key]
    if actual != expected:
        sys.exit(f"{name}: checksum mismatch for {url}: expected {expected}, got {actual}")
    install_dir.mkdir(parents=True, exist_ok=True)
    target = install_dir / name
    target.write_bytes(data)
    target.chmod(target.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    print(f"Installed {name} {version} to {target}")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(f"usage: {sys.argv[0]} NAME INSTALL_DIR")
    main(sys.argv[1], Path(sys.argv[2]))
