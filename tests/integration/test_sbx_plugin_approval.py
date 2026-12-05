"""Check SBX plugin packaging without custom command approval hooks."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from test_ai_plugin_folders import MARKETPLACE, copy_authored_marketplace

from chezmoi_cli import ChezmoiCli


@pytest.mark.skipif(shutil.which("agy") is None, reason="AGY is not installed")
def test_portable_plugin_passes_native_agy_validation(tmp_path: Path) -> None:
    source = tmp_path / "source"
    destination = tmp_path / "destination"
    copy_authored_marketplace(source)
    plugin = destination / MARKETPLACE / "plugins/agent-workflows"
    (plugin / "skills").mkdir(parents=True)
    cli = ChezmoiCli(
        source=source,
        destination=destination,
        config="/dev/null",
        config_format="toml",
        cache=tmp_path / "cache",
        persistent_state=tmp_path / "state.boltdb",
        no_tty=True,
    )
    applied = cli.apply(plugin / "plugin.json", plugin / "skills/sbx-sandboxes", exclude=("scripts",)).run()
    assert applied.returncode == 0, applied.stderr
    result = subprocess.run(
        ["agy", "plugin", "validate", str(plugin), "--json"], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stdout + result.stderr
    report = json.loads(result.stdout)
    assert report["components"]["hooks"] == 0
    assert report["components"]["skills"] == 1
