#!/usr/bin/python3 -I
"""Record a call and print its set result. The runner copies this file into the guest for each mocked command.

It uses only the standard library, because the guest does not have this package.
"""

import json
import re
import shlex
import sys
from pathlib import Path


def main() -> int:
    script = Path(sys.argv[0])
    root = script.parent.parent
    args = sys.argv[1:]
    with (root / "calls.jsonl").open("a", encoding="utf-8") as calls:
        calls.write(json.dumps({"command": script.name, "args": args}) + "\n")
    for mock in json.loads((root / "mocks.json").read_text(encoding="utf-8")):
        if mock["command"] == script.name and re.search(mock["pattern"], shlex.join(args)):
            sys.stdout.write(mock["stdout"])
            return mock["exit_code"]
    print(f"{script.name}: this trial has no result for these arguments", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
