import re
import shutil
import subprocess
from pathlib import Path

import pytest

from chezmoi_cli import ChezmoiCli


@pytest.fixture(scope="module", autouse=True)
def skip_if_zellij_missing(host):
    """Skip layout tests if zellij is not installed on the target host."""
    if host.run("command -v zellij").rc != 0:
        pytest.skip("zellij binary not found; skipping layout validation")


@pytest.mark.integration
def test_zellij_layout_valid(host, layout_name, chezmoi_dest):
    """Verify that each deployed Zellij layout is valid."""
    # Check if the layout was actually deployed to the destination.
    # Templates that evaluate to empty are deleted by chezmoi.
    layout_path = chezmoi_dest / ".config" / "zellij" / "layouts" / f"{layout_name}.kdl"
    if not host.file(str(layout_path)).exists:
        pytest.skip(f"Layout '{layout_name}' not deployed in this environment")

    # zellij --layout <path> setup --check will fail if the layout is syntactically invalid
    # or contains unknown nodes.
    result = host.run(f"zellij --layout {layout_path} setup --check")
    assert result.rc == 0, f"Zellij layout '{layout_name}' is invalid.\nstderr: {result.stderr}"
    assert result.stdout, f"Zellij layout '{layout_name}' validation returned no output."


def _render_layout(repo_root: Path, tmp_path: Path, name: str) -> Path:
    cli = ChezmoiCli(config="/dev/null", config_format="toml", source=repo_root, destination=tmp_path)
    rendered = cli.cat(tmp_path / ".config" / "zellij" / "layouts" / f"{name}.kdl").run(check=True).stdout
    layout_file = tmp_path / f"{name}.kdl"
    layout_file.write_text(rendered, encoding="utf-8")
    return layout_file


def test_rendered_zjstatus_layout_keeps_hidden_floating_beads_drawer(repo_root: Path, tmp_path: Path):
    """Verify zjstatus layout keeps the hidden floating Beads drawer with main pane focus."""
    layout_file = _render_layout(repo_root, tmp_path, "zjstatus")
    content = layout_file.read_text(encoding="utf-8")

    assert "tab hide_floating_panes=true" in content
    assert "pane focus=true" in content
    assert "floating_panes {" in content
    assert 'pane name="Beads" x="65%" y="2%" width="34%" height="94%"' in content
    assert 'args "beads" "browse" "--listen-auto" "--stay-open" "--watch-panes"' in content
    assert "close_on_exit true" in content
    assert "Alt+/ bars · Alt+? help" in content

    if shutil.which("zellij") is not None:
        check = subprocess.run(
            ["zellij", "--layout", str(layout_file), "setup", "--check"],
            capture_output=True,
            text=True,
            check=False,
        )
        assert check.returncode == 0, f"Rendered zjstatus.kdl is invalid.\nstderr: {check.stderr}"


def test_rendered_project_layout_horizontal_top_beads_and_focused_bottom_chat(repo_root: Path, tmp_path: Path):
    """Verify project layout places Beads/PRs in a top row and focuses the full-width bottom stack."""
    layout_file = _render_layout(repo_root, tmp_path, "project")
    content = layout_file.read_text(encoding="utf-8")

    assert 'pane split_direction="horizontal"' in content
    assert 'pane split_direction="vertical" size="30%"' in content
    assert 'pane name="Beads" size="75%"' in content
    assert 'pane name="PRs" size="25%"' in content
    assert 'pane stacked=true size="70%" focus=true' in content
    assert 'pane name="host" expanded=true focus=true' in content
    assert 'pane name="guest (openshell)"' in content

    top_row_start = content.index('pane split_direction="vertical" size="30%"')
    bottom_stack_start = content.index('pane stacked=true size="70%" focus=true')
    assert top_row_start < bottom_stack_start
    top_row = content[top_row_start:bottom_stack_start]
    assert "focus=true" not in top_row

    beads_block = re.search(
        r'pane name="Beads"[^\{]*\{([^}]*)\}',
        content,
        flags=re.DOTALL,
    )
    assert beads_block is not None, f"Expected Beads pane block in rendered project.kdl:\n{content}"
    beads_body = beads_block.group(1)
    assert 'args "beads" "browse" "--listen-auto" "--stay-open" "--watch-panes"' in beads_body
    assert "close_on_exit true" in beads_body

    if shutil.which("zellij") is not None:
        check = subprocess.run(
            ["zellij", "--layout", str(layout_file), "setup", "--check"],
            capture_output=True,
            text=True,
            check=False,
        )
        assert check.returncode == 0, f"Rendered project.kdl is invalid.\nstderr: {check.stderr}"
