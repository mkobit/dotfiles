from __future__ import annotations

import json
import subprocess
from pathlib import Path
from unittest.mock import patch

from typer.testing import CliRunner

from termbud.cli.beads import _enrich_bead_ids, _format_picker_input, _pick_pane_fzf_args
from termbud.lib.beads import extract_recent_bead_ids
from termbud.main import app

runner = CliRunner()


def _make_beads_repo(tmp_path: Path, prefix: str = "demo") -> Path:
    beads_dir = tmp_path / ".beads"
    beads_dir.mkdir(parents=True)
    (beads_dir / "config.yaml").write_text(f'issue-prefix: "{prefix}"\n', encoding="utf-8")
    (beads_dir / "metadata.json").write_text(
        json.dumps({"dolt_database": prefix, "project_id": "proj-123"}),
        encoding="utf-8",
    )
    return tmp_path


def test_extract_recent_bead_ids_orders_by_last_seen():
    text = "Started on demo-a1b\nBlocked by demo-c2d and demo-e3f.1\nResumed \x1b[33mdemo-a1b\x1b[0m after fix\n"
    assert extract_recent_bead_ids(text, "demo") == ["demo-a1b", "demo-e3f.1", "demo-c2d"]


def test_enrich_bead_ids_preserves_order_and_prunes_false_positives(tmp_path):
    fake_stdout = "◐ demo-a1b P1 First issue\n○ demo-c2d.2 P2 Child issue\n"
    completed = subprocess.CompletedProcess(
        args=["bd"],
        returncode=0,
        stdout=fake_stdout,
        stderr="Issue demo-zzz not found\n",
    )
    with patch("termbud.cli.beads.subprocess.run", return_value=completed) as mock_run:
        entries = _enrich_bead_ids(["bd"], tmp_path, ["demo-c2d.2", "demo-zzz", "demo-a1b"])

    assert entries == [
        ("demo-c2d.2", "○ demo-c2d.2 P2 Child issue"),
        ("demo-a1b", "◐ demo-a1b P1 First issue"),
    ]
    called_cmd = mock_run.call_args.args[0]
    assert called_cmd == [
        "bd",
        "-C",
        str(tmp_path),
        "show",
        "--short",
        "--id=demo-c2d.2",
        "--id=demo-zzz",
        "--id=demo-a1b",
    ]


def test_pick_pane_fzf_args_includes_preview_toggles_and_copy_bind(tmp_path):
    with patch("termbud.cli.beads._resolve_bat_bin", return_value="/usr/local/bin/bat"):
        args = _pick_pane_fzf_args(["bd"], tmp_path, "wl-copy")
    header_idx = args.index("--header")
    assert args[header_idx + 1] == "Enter open · ^d deps · ^v show · ^b md · ^/ layout · ^y copy"
    preview_idx = args.index("--preview")
    assert args[preview_idx + 1] == f"bd -C {tmp_path} show --id={{1}}"
    preview_win_idx = args.index("--preview-window")
    assert args[preview_win_idx + 1] == "right:55%:wrap,<45(down:60%:wrap)"
    preview2_idx = args.index("--preview2")
    assert args[preview2_idx + 1] == f"bd -C {tmp_path} dep tree {{1}} --direction=both"
    preview2_win_idx = args.index("--preview2-window")
    assert args[preview2_win_idx + 1] == "40%:wrap:hidden"
    preview2_label_idx = args.index("--preview2-label")
    assert args[preview2_label_idx + 1] == " deps "
    layout_idx = args.index("--layout")
    assert args[layout_idx + 1] == "reverse"
    assert "--bind=ctrl-d:toggle-preview2" in args
    assert f"--bind=ctrl-v:change-preview(bd -C {tmp_path} show --id={{1}})" in args
    assert (
        f"--bind=ctrl-b:change-preview(bd -C {tmp_path} show --id={{1}} --no-color"
        " | /usr/local/bin/bat -l markdown --style=plain --color=always)"
    ) in args
    assert "--bind=ctrl-/:change-preview-window(right:55%:wrap|down:60%:wrap|hidden)" in args
    assert "--bind=alt-j:preview2-down,alt-k:preview2-up" in args
    assert any("ctrl-y:execute-silent(printf '%s' {1} | wl-copy)" in arg for arg in args)
    assert "--with-nth" in args
    assert "2.." in args


def test_pick_pane_fzf_args_ctrl_b_falls_back_without_bat(tmp_path):
    with patch("termbud.cli.beads._resolve_bat_bin", return_value=None):
        args = _pick_pane_fzf_args(["bd"], tmp_path, "wl-copy")
    assert f"--bind=ctrl-b:change-preview(bd -C {tmp_path} show --id={{1}})" in args


def test_format_picker_input_tab_delimited():
    formatted = _format_picker_input([("demo-a1b", "◐ demo-a1b P1 Title")])
    assert formatted == "demo-a1b\t◐ demo-a1b P1 Title"


def test_pick_pane_cli_dumps_screen_enriches_and_opens_selected(tmp_path, monkeypatch):
    repo = _make_beads_repo(tmp_path, prefix="demo")
    monkeypatch.setenv("ZELLIJ", "0")
    calls: list[list[str]] = []

    def fake_run(cmd, **kwargs):
        calls.append(list(cmd))
        if cmd[:3] == ["zellij", "action", "dump-screen"]:
            return subprocess.CompletedProcess(
                cmd, 0, stdout="old demo-111\nrecent demo-222\nfake demo-999\n", stderr=""
            )
        if "show" in cmd and "--short" in cmd:
            return subprocess.CompletedProcess(
                cmd,
                0,
                stdout="○ demo-222 P2 Recent\n✓ demo-111 P3 Old\n",
                stderr="Issue demo-999 not found\n",
            )
        if cmd[0] == "fzf":
            assert kwargs["input"] == "demo-222\t○ demo-222 P2 Recent\ndemo-111\t✓ demo-111 P3 Old"
            return subprocess.CompletedProcess(cmd, 0, stdout="demo-222\t○ demo-222 P2 Recent\n", stderr="")
        if "show" in cmd and "--watch" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    with (
        patch("termbud.cli.beads.resolve_bd_cmd", return_value=["bd"]),
        patch("termbud.cli.beads.platform_cmds", return_value=("xdg-open", "wl-copy")),
        patch("termbud.cli.beads.zellij_action"),
        patch("termbud.cli.beads.subprocess.run", side_effect=fake_run),
    ):
        result = runner.invoke(app, ["beads", "pick-pane", "--cwd", str(repo)])

    assert result.exit_code == 0
    assert ["zellij", "action", "dump-screen", "--full"] in calls
    assert ["bd", "-C", str(repo), "show", "--id=demo-222", "--watch"] in calls


def test_pick_pane_cli_visible_only_omits_full_flag(tmp_path, monkeypatch):
    repo = _make_beads_repo(tmp_path, prefix="demo")
    monkeypatch.setenv("ZELLIJ", "0")
    dump_cmds: list[list[str]] = []

    def fake_run(cmd, **kwargs):
        if cmd[:3] == ["zellij", "action", "dump-screen"]:
            dump_cmds.append(list(cmd))
            return subprocess.CompletedProcess(cmd, 0, stdout="no beads here\n", stderr="")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    with (
        patch("termbud.cli.beads.resolve_bd_cmd", return_value=["bd"]),
        patch("termbud.cli.beads.subprocess.run", side_effect=fake_run),
    ):
        result = runner.invoke(app, ["beads", "pick-pane", "--cwd", str(repo), "--visible-only"])

    assert result.exit_code == 0
    assert dump_cmds == [["zellij", "action", "dump-screen"]]


def test_pick_pane_cli_from_file_works_without_zellij_env(tmp_path, monkeypatch):
    repo = _make_beads_repo(tmp_path, prefix="demo")
    monkeypatch.delenv("ZELLIJ", raising=False)
    capture = tmp_path / "dump.txt"
    capture.write_text("check demo-abc.1 now\n", encoding="utf-8")

    def fake_run(cmd, **kwargs):
        if "show" in cmd and "--short" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="○ demo-abc.1 P2 Task\n", stderr="")
        if cmd[0] == "fzf":
            # Simulate user pressing Esc (cancelled)
            return subprocess.CompletedProcess(cmd, 130, stdout="", stderr="")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    with (
        patch("termbud.cli.beads.resolve_bd_cmd", return_value=["bd"]),
        patch("termbud.cli.beads.platform_cmds", return_value=("xdg-open", "wl-copy")),
        patch("termbud.cli.beads.subprocess.run", side_effect=fake_run),
    ):
        result = runner.invoke(
            app,
            ["beads", "pick-pane", "--cwd", str(repo), "--from-file", str(capture)],
        )

    assert result.exit_code == 0


def test_pick_pane_cli_exits_nonzero_outside_beads_repo(tmp_path):
    result = runner.invoke(app, ["beads", "pick-pane", "--cwd", str(tmp_path)])
    assert result.exit_code == 1
    assert "not in a Beads repository" in result.output


def test_pick_pane_cli_exits_nonzero_without_zellij_or_from_file(tmp_path, monkeypatch):
    repo = _make_beads_repo(tmp_path, prefix="demo")
    monkeypatch.delenv("ZELLIJ", raising=False)
    with patch("termbud.cli.beads.resolve_bd_cmd", return_value=["bd"]):
        result = runner.invoke(app, ["beads", "pick-pane", "--cwd", str(repo)])
    assert result.exit_code == 1
    assert "Zellij" in result.output
