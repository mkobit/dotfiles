"""Commit verified catalogs to Renovate branches.

This step has the write token, so it uses only the standard library and `gh`, and it does no downloads.
"""

import argparse
import base64
import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any, TypedDict
from urllib.parse import quote

from bin_updater.catalog_guard import DATA, parse_catalog, read_blob, validate_update

BRANCH_PREFIX = "renovate/pilot-"
BRANCH = re.compile(rf"{re.escape(BRANCH_PREFIX)}[a-zA-Z0-9][a-zA-Z0-9._-]*")
CATALOG_DIR = f"{DATA}/bin"


class Update(TypedDict):
    branch: str
    path: str
    content: str


def gh_api(*args: str, body: dict[str, str] | None = None) -> Any:
    command = ["gh", "api", *args]
    if body is not None:
        command += ["--input", "-"]
    result = subprocess.run(
        command, input=json.dumps(body) if body is not None else None, text=True, stdout=subprocess.PIPE, check=True
    )
    return json.loads(result.stdout)


def publish(update: Update, baseline: str, repo: str) -> None:
    branch, path, content = update["branch"], update["path"], update["content"]
    if not BRANCH.fullmatch(branch) or not path.startswith(f"{CATALOG_DIR}/"):
        raise ValueError("Update is outside the Renovate branches and binary catalogs")
    # The generated file is untrusted here. Permit only a new version and its checksums.
    version = validate_update(path, read_blob(baseline, path), content)
    url = f"repos/{repo}/contents/{path}"
    current = gh_api(f"{url}?ref={quote(branch, safe='')}")
    if parse_catalog(path, base64.b64decode(current["content"]).decode()).entry["version"] != version:
        raise ValueError(f"The version on {branch} changed after generation")
    gh_api(
        "--method",
        "PUT",
        url,
        body={
            "message": f"Add verified checksums for {Path(path).stem} {version}",
            "content": base64.b64encode(content.encode()).decode(),
            "sha": current["sha"],  # GitHub rejects the commit if the file changed.
            "branch": branch,
        },
    )
    print(f"{branch}: added checksums for {Path(path).stem} {version}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("updates", type=Path)
    args = parser.parse_args()
    for update in json.loads(args.updates.read_text()):
        publish(update, os.environ["BIN_UPDATER_TRUSTED_MAIN"], os.environ["GITHUB_REPOSITORY"])


if __name__ == "__main__":
    main()
