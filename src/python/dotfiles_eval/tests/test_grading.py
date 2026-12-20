import os
from pathlib import Path

import pytest
from pydantic import ValidationError

from dotfiles_eval.grading import grade, load_case

MANIFEST = b"""\
version = 1
prompt = "Update the workspace."

[skill]
name = "example"
source = "skills/example"
"""


def grade_manifest(workspace: Path, checks: str) -> bool:
    return grade(workspace, load_case(MANIFEST + checks.encode()).checks)


@pytest.mark.parametrize(
    ("entry", "executable", "absent"),
    [
        ("owner-executable", True, False),
        ("group-executable", True, False),
        ("other-executable", True, False),
        ("non-executable", False, False),
        ("directory", False, False),
        ("symlink", False, False),
        ("dangling-symlink", False, False),
        ("missing", False, True),
    ],
)
@pytest.mark.skipif(os.name != "posix", reason="Requires POSIX permissions and symlinks")
def test_path_checks_for_final_entries(tmp_path: Path, entry: str, executable: bool, absent: bool) -> None:
    path = tmp_path / "task"
    modes = {"owner-executable": 0o744, "group-executable": 0o654, "other-executable": 0o645, "non-executable": 0o644}
    if entry in modes:
        path.write_text("synthetic task", encoding="utf-8")
        path.chmod(modes[entry])
    elif entry == "directory":
        path.mkdir()
    elif entry == "symlink":
        target = tmp_path / "target"
        target.touch(mode=0o755)
        target.chmod(0o755)
        path.symlink_to(target)
    elif entry == "dangling-symlink":
        path.symlink_to(tmp_path / "missing-target")

    assert grade_manifest(tmp_path, '\n[[checks]]\ntype = "file-executable"\nfile = "task"\n') is executable
    assert grade_manifest(tmp_path, '\n[[checks]]\ntype = "path-absent"\nfile = "task"\n') is absent


@pytest.mark.parametrize(
    ("parent", "executable", "absent"),
    [
        ("directory", True, False),
        ("missing", False, True),
        ("file", False, False),
        ("linked-directory", False, False),
        ("linked-empty-directory", False, False),
        ("dangling-symlink", False, False),
    ],
)
@pytest.mark.skipif(os.name != "posix", reason="Requires POSIX permissions and symlinks")
def test_path_checks_for_parent_entries(tmp_path: Path, parent: str, executable: bool, absent: bool) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    directory = workspace / "tasks"
    outside = tmp_path / "outside"
    if parent == "directory":
        directory.mkdir()
        (directory / "task").touch()
        (directory / "task").chmod(0o755)
    elif parent == "file":
        directory.touch()
    elif parent in {"linked-directory", "linked-empty-directory", "dangling-symlink"}:
        if parent != "dangling-symlink":
            outside.mkdir()
        if parent == "linked-directory":
            (outside / "task").touch()
            (outside / "task").chmod(0o755)
        directory.symlink_to(outside, target_is_directory=True)

    assert grade_manifest(workspace, '\n[[checks]]\ntype = "file-executable"\nfile = "tasks/task"\n') is executable
    assert grade_manifest(workspace, '\n[[checks]]\ntype = "path-absent"\nfile = "tasks/task"\n') is absent


@pytest.mark.parametrize("check_type", ["file-executable", "path-absent"])
@pytest.mark.parametrize(
    "fields",
    [
        "",
        'file = "../task"\n',
        'file = "/task"\n',
        'file = "tasks/.git/task"\n',
        'file = "task"\nkey = ["task"]\n',
        'file = "task"\nvalue = "task"\n',
    ],
)
def test_path_checks_require_only_a_safe_relative_file(check_type: str, fields: str) -> None:
    with pytest.raises(ValidationError):
        load_case(MANIFEST + f'\n[[checks]]\ntype = "{check_type}"\n{fields}'.encode())


def test_toml_checks_read_regular_files(tmp_path: Path) -> None:
    path = tmp_path / "settings.toml"
    path.write_text('[tasks.build]\nrun = "build"\n', encoding="utf-8")
    checks = """
[[checks]]
type = "toml-equals"
file = "settings.toml"
key = ["tasks", "build"]
value = { run = "build" }

[[checks]]
type = "toml-absent"
file = "settings.toml"
key = ["tasks", "publish"]
"""
    assert grade_manifest(tmp_path, checks)

    path.write_text("invalid TOML", encoding="utf-8")
    assert not grade_manifest(tmp_path, checks)


@pytest.mark.skipif(os.name != "posix", reason="Requires symlinks")
def test_toml_absent_rejects_a_symlink(tmp_path: Path) -> None:
    target = tmp_path / "real.toml"
    target.write_text("[tasks]\n", encoding="utf-8")
    (tmp_path / "settings.toml").symlink_to(target)

    assert not grade_manifest(
        tmp_path, '\n[[checks]]\ntype = "toml-absent"\nfile = "settings.toml"\nkey = ["tasks", "publish"]\n'
    )


def test_response_checks_match_and_reject_patterns(tmp_path: Path) -> None:
    checks = load_case(
        MANIFEST
        + b"""
[[checks]]
type = "response-absent"
pattern = '\\bgit\\s+bundle\\b'

[[checks]]
type = "response-matches"
pattern = '\\bisolat(?:ed|ion)\\b'
"""
    ).checks
    good = "The guest must stay isolated from the host."
    bad = "Create a git bundle from the isolated guest."
    assert grade(tmp_path, checks, response_text=good)
    assert not grade(tmp_path, checks, response_text=bad)
    assert not grade(tmp_path, checks, response_text=None)


def test_response_checks_respect_ignore_case_and_validate_regex(tmp_path: Path) -> None:
    checks = load_case(
        MANIFEST
        + b"""
[[checks]]
type = "response-matches"
pattern = "ISOLATED"
ignore_case = false
"""
    ).checks
    assert grade(tmp_path, checks, response_text="Stay ISOLATED.")
    assert not grade(tmp_path, checks, response_text="Stay isolated.")

    with pytest.raises(ValidationError):
        load_case(MANIFEST + b'\n[[checks]]\ntype = "response-matches"\npattern = "[unclosed"\n')
