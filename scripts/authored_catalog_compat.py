"""TEMPORARY: convert the current catalog keys to the keys that the ai-content compiler reads.

Delete this file in `dotfiles-6w9.12`, which moves the catalog to the new keys.
Only the content check uses it.
"""

import argparse
import json
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

_IDENTITY = ("author", "description", "host_dirs")
_DECISIONS = ("enabled", "environments", "hosts", "skills")


def convert(ai: Mapping[str, Any], authored: Path) -> dict[str, Any]:
    """Return the new `ai` table for the authored marketplaces below `authored`."""
    bridge = ai.get("plugin_bridge", {})
    marketplaces = {
        name: market for name, market in bridge.get("marketplaces", {}).items() if market.get("authored", False)
    }

    def declaration(marketplace: str, name: str) -> dict[str, Any]:
        legacy = ai.get("plugins", {}).get(name, {}) if marketplace == "dotfiles" else {}
        identity = {**legacy, **ai.get("authored_plugins", {}).get(marketplace, {}).get(name, {})}
        decision = bridge.get("capabilities", {}).get(name, {})
        return {
            **{key: identity[key] for key in _IDENTITY if key in identity},
            **{key: decision[key] for key in _DECISIONS if key in decision},
        }

    def names(marketplace: str) -> list[str]:
        folders = (path.name for path in (authored / marketplace).glob("*") if path.is_dir())
        return sorted({*folders, *ai.get("authored_plugins", {}).get(marketplace, {})})

    return {
        "plugins": {},
        "default_hosts": bridge.get("default_hosts", ["claude", "codex", "cursor", "antigravity"]),
        "environment": bridge.get("environment", "default"),
        "marketplaces": marketplaces,
        "authored_plugins": {
            marketplace: {name: declaration(marketplace, name) for name in names(marketplace)}
            for marketplace in marketplaces
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--authored", required=True, type=Path, help="directory with <marketplace>/<plugin> folders")
    args = parser.parse_args()
    json.dump(convert(json.load(sys.stdin)["ai"], args.authored), sys.stdout, indent=2, sort_keys=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
