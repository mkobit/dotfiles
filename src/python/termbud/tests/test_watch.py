from io import StringIO
from pathlib import Path
from types import SimpleNamespace

from rich.console import Console

from termbud.cli.watch import _resolve_tool_cmd, build_beads_table, build_prs_table


def _render(renderable) -> str:
    buf = StringIO()
    console = Console(file=buf, force_terminal=False, width=120)
    console.print(renderable)
    return buf.getvalue()


def test_build_prs_table_empty():
    out = _render(build_prs_table([], "12:00:00", 120))
    assert "No open pull requests" in out
    assert "12:00:00" in out


def test_build_prs_table_rows():
    prs = [
        {
            "number": 42,
            "title": "Fix widget",
            "isDraft": False,
            "reviewDecision": "APPROVED",
            "statusCheckRollup": [{"conclusion": "SUCCESS"}],
        },
        {
            "number": 43,
            "title": "WIP feature",
            "isDraft": True,
            "reviewDecision": "CHANGES_REQUESTED",
            "statusCheckRollup": [{"conclusion": "FAILURE"}, {"conclusion": "FAILURE"}],
        },
        {
            "number": 44,
            "title": "Pending checks",
            "isDraft": False,
            "reviewDecision": "REVIEW_REQUIRED",
            "statusCheckRollup": [{"status": "IN_PROGRESS"}],
        },
    ]
    out = _render(build_prs_table(prs, "12:05:00", 120))
    assert "#42" in out
    assert "Fix widget" in out
    assert "[draft] WIP feature" in out
    assert "✗2" in out
    assert "●" in out
    assert "✓" in out
    assert "?" in out


def test_build_beads_table_empty():
    out = _render(build_beads_table([], "12:00:00", 30))
    assert "No ready issues" in out


def test_build_beads_table_rows():
    issues = [
        {"id": "bd-1", "title": "Urgent bug", "priority": 0, "issue_type": "bug"},
        {"id": "bd-2", "title": "Feature work", "priority": 1, "type": "task"},
        {"id": "bd-3", "title": "Low priority", "priority": 3},
    ]
    out = _render(build_beads_table(issues, "12:01:00", 30))
    assert "P0" in out
    assert "bd-1" in out
    assert "Urgent bug" in out
    assert "P1" in out
    assert "task" in out
    assert "P3" in out


def test_resolve_tool_cmd_direct_path(monkeypatch, tmp_path):
    monkeypatch.setattr("termbud.cli.watch.shutil.which", lambda name: f"/usr/bin/{name}" if name == "bd" else None)
    assert _resolve_tool_cmd("bd", tmp_path) == ["bd"]


def test_resolve_tool_cmd_mise_fallback(monkeypatch, tmp_path):
    def fake_which(name: str) -> str | None:
        return "/home/user/.local/bin/mise" if name == "mise" else None

    def fake_run(cmd, **kwargs):
        assert cmd == ["/home/user/.local/bin/mise", "which", "bd"]
        assert kwargs["cwd"] == tmp_path
        return SimpleNamespace(returncode=0, stdout="/mise/installs/bd\n")

    monkeypatch.setattr("termbud.cli.watch.shutil.which", fake_which)
    monkeypatch.setattr("termbud.cli.watch.subprocess.run", fake_run)
    assert _resolve_tool_cmd("bd", tmp_path) == ["/home/user/.local/bin/mise", "exec", "--", "bd"]


def test_resolve_tool_cmd_missing(monkeypatch, tmp_path):
    monkeypatch.setattr("termbud.cli.watch.shutil.which", lambda _name: None)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "no-home")
    assert _resolve_tool_cmd("bd", tmp_path) is None
