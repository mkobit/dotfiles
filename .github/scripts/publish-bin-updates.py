#!/usr/bin/env python3
"""Delegate binary update publication to the bin-updater-publish package CLI."""

import os
import sys

os.execvp(  # noqa: S606
    "uv",
    ["uv", "run", "--frozen", "--no-sync", "--package", "bin-updater", "bin-updater-publish", *sys.argv[1:]],
)
