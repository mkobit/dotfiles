"""Verify that each Renovate base image uses its exact release digest."""

import re
import subprocess
from pathlib import Path

DOCKERFILE = Path(__file__).with_name("Dockerfile")
VERSIONED_PIN = re.compile(r"ghcr\.io/[^\s@:]+:[0-9]+\.[0-9]+\.[0-9]+(?:-full)?@sha256:[a-f0-9]{64}")


def main() -> None:
    instructions = [line.split() for line in DOCKERFILE.read_text().splitlines()]
    base_images = [fields for fields in instructions if fields and fields[0].upper() == "FROM"]
    if not base_images:
        raise SystemExit("No base images found in the Renovate Dockerfile")

    for instruction in base_images:
        if len(instruction) < 2 or not VERSIONED_PIN.fullmatch(instruction[1]):
            raise SystemExit(f"Base image must have an exact version and SHA-256 digest: {' '.join(instruction)}")
        tag, pinned_digest = instruction[1].split("@", 1)
        release_digest = subprocess.check_output(
            ["docker", "buildx", "imagetools", "inspect", "--format", "{{.Manifest.Digest}}", tag],
            text=True,
        ).strip()
        if release_digest != pinned_digest:
            raise SystemExit(f"Base image digest does not match the release tag: {tag}")


if __name__ == "__main__":
    main()
