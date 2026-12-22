from __future__ import annotations

from pathlib import Path

import pytest

from skill_filter import cursor_local

NAME = "retired"
FILES = {
    ".cursor-plugin/plugin.json": '{"name":"retired"}\n',
    "skills/one/SKILL.md": "# One\n",
}


def _copy(local: Path, name: str = NAME) -> Path:
    target = local / name
    for relative, text in FILES.items():
        path = target / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return target


@pytest.fixture
def local(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Register the digest of an untouched copy as the only retired copy."""
    reference = _copy(tmp_path / "reference")
    digest = cursor_local._digest(reference)
    assert digest is not None
    monkeypatch.setattr(cursor_local, "RETIRED", {NAME: digest})
    local = tmp_path / ".cursor/plugins/local"
    local.mkdir(parents=True)
    return local


def test_removes_an_unchanged_retired_copy(
    tmp_path: Path, local: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    target = _copy(local)

    cursor_local.reconcile(tmp_path, {})

    assert not target.exists()
    assert f"Removed retired Cursor plugin copy {target}" in capsys.readouterr().err


@pytest.mark.parametrize("change", ["edit", "add", "delete", "empty-dir", "symlink"])
def test_keeps_and_reports_a_changed_retired_copy(
    tmp_path: Path, local: Path, capsys: pytest.CaptureFixture[str], change: str
) -> None:
    target = _copy(local)
    skill = target / "skills/one/SKILL.md"
    if change == "edit":
        skill.write_text("# Mine\n", encoding="utf-8")
    elif change == "add":
        (target / ".notes").write_text("Mine\n", encoding="utf-8")
    elif change == "delete":
        skill.unlink()
    elif change == "empty-dir":
        (target / "rules").mkdir()
    else:
        outside = tmp_path / "outside.md"
        outside.write_text("# One\n", encoding="utf-8")
        skill.unlink()
        skill.symlink_to(outside)

    cursor_local.reconcile(tmp_path, {})

    assert (target / ".cursor-plugin/plugin.json").is_file()
    assert f"Unowned Cursor plugin {target}" in capsys.readouterr().err


def test_keeps_an_identical_copy_under_another_name(
    tmp_path: Path, local: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    target = _copy(local, "manual")

    cursor_local.reconcile(tmp_path, {})

    assert target.is_dir()
    assert f"Unowned Cursor plugin {target}" in capsys.readouterr().err


def test_keeps_a_symlinked_plugin_directory(
    tmp_path: Path, local: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    checkout = _copy(tmp_path / "checkout")
    (local / NAME).symlink_to(checkout)

    cursor_local.reconcile(tmp_path, {})

    assert (local / NAME).is_symlink()
    assert (checkout / "skills/one/SKILL.md").is_file()
    assert f"Unowned Cursor plugin {local / NAME}" in capsys.readouterr().err


def test_does_not_report_or_remove_an_external_plugin(
    tmp_path: Path, local: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    target = _copy(local)

    cursor_local.reconcile(tmp_path, {}, {NAME})

    assert target.is_dir()
    assert capsys.readouterr().err == ""


def test_ignores_hidden_directories_and_files(
    tmp_path: Path, local: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (local / ".dotfiles-staging").mkdir()
    (local / "notes.txt").write_text("Notes\n", encoding="utf-8")

    cursor_local.reconcile(tmp_path, {})

    assert capsys.readouterr().err == ""
