from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.parametrize(
    "module_name",
    [
        "termbud.lib.beads",
        "termbud.lib.zellij",
        "termbud.hooks.beads",
    ],
)
def test_stdlib_only_modules_do_not_import_typer_or_rich(module_name: str) -> None:
    repo_src = Path(__file__).resolve().parents[1]
    env = {**os.environ, "PYTHONPATH": str(repo_src)}
    code = f"import sys, {module_name}; assert 'typer' not in sys.modules and 'rich' not in sys.modules"
    proc = subprocess.run(
        [sys.executable, "-c", code],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"{module_name} imported typer or rich: {proc.stderr}"
