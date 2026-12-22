"""Run the Renovate pilot using the image loaded by Buildx."""

import os
import subprocess
from pathlib import Path

CONFIG = Path(__file__).resolve().with_name("config.ts")
HELPER_TOKEN = "BIN_UPDATER_DRY_RUN_GITHUB_TOKEN"
TRUSTED_MAIN = "BIN_UPDATER_TRUSTED_MAIN"


def main() -> None:
    if not os.environ.get(HELPER_TOKEN) or not os.environ.get("RENOVATE_TOKEN"):
        raise SystemExit("The pilot requires the read-only GitHub Actions token")

    remote_main = subprocess.check_output(
        ["git", "ls-remote", "--exit-code", "origin", "refs/heads/main"],
        text=True,
    ).split()[0]
    if remote_main != os.environ[TRUSTED_MAIN]:
        raise SystemExit("Main advanced since this run was queued. Start a new run from main.")

    subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "--init",
            "--pull=never",
            "--mount",
            f"type=bind,source={CONFIG},target=/opt/renovate-config.ts,readonly",
            "--env",
            HELPER_TOKEN,
            "--env",
            TRUSTED_MAIN,
            "--env",
            "RENOVATE_TOKEN",
            "--env",
            "RENOVATE_CONFIG_FILE=/opt/renovate-config.ts",
            os.environ["IMAGE_ID"],
            "--dry-run=full",
            "--automerge=false",
        ],
        check=True,
    )


if __name__ == "__main__":
    main()
