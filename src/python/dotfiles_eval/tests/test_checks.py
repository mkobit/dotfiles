import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
from pydantic import ValidationError

from dotfiles_eval import checks
from dotfiles_eval.schema import load_case

MANIFEST = b"""\
version = 1
prompt = "Update the workspace."

[skill]
name = "example"
source = "skills/example"
"""


ENGINE = Path(checks.__file__)


def write_case(directory: Path, body: str) -> Path:
    path = directory / "case.toml"
    path.write_bytes(MANIFEST + body.encode())
    return path


def grade_manifest(workspace: Path, body: str, response_text: str | None = None) -> bool:
    """Run the engine on a manifest that the strict schema also accepts."""
    with tempfile.TemporaryDirectory() as inputs:
        manifest = write_case(Path(inputs), body)
        load_case(manifest.read_bytes())
        response = None
        if response_text is not None:
            response = Path(inputs) / "response.txt"
            response.write_text(response_text, encoding="utf-8")
        return all(result.passed for result in checks.run_checks(manifest, workspace, response))


def run_script(*args: Path) -> subprocess.CompletedProcess[str]:
    # -I and -S remove site-packages, so the script can use only the standard library.
    return subprocess.run([sys.executable, "-I", "-S", ENGINE, *args], capture_output=True, text=True, check=False)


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


@pytest.mark.parametrize(
    ("document", "expected", "passed"),
    [
        ("locked = true", "true", True),
        ("locked = false", "false", True),
        ("locked = false", "true", False),
        ("", "false", False),
        ("locked = 1", "true", False),
        ("locked = 0", "false", False),
        ('locked = "true"', "true", False),
        ("locked = true", '"true"', False),
        ("locked = { ci = true }", "{ ci = true }", True),
        ("locked = { ci = 1 }", "{ ci = true }", False),
        ("locked = { ci = true, dev = true }", "{ ci = true }", False),
    ],
)
def test_toml_equals_compares_booleans_by_type(tmp_path: Path, document: str, expected: str, passed: bool) -> None:
    (tmp_path / "settings.toml").write_text(document, encoding="utf-8")
    check = f'\n[[checks]]\ntype = "toml-equals"\nfile = "settings.toml"\nkey = ["locked"]\nvalue = {expected}\n'

    assert grade_manifest(tmp_path, check) is passed


@pytest.mark.skipif(os.name != "posix", reason="Requires symlinks")
def test_toml_absent_rejects_a_symlink(tmp_path: Path) -> None:
    target = tmp_path / "real.toml"
    target.write_text("[tasks]\n", encoding="utf-8")
    (tmp_path / "settings.toml").symlink_to(target)

    assert not grade_manifest(
        tmp_path, '\n[[checks]]\ntype = "toml-absent"\nfile = "settings.toml"\nkey = ["tasks", "publish"]\n'
    )


def test_file_matches_reads_lines_of_a_regular_file(tmp_path: Path) -> None:
    body = '\n[[checks]]\ntype = "file-matches"\nfile = "task"\npattern = \'^echo done$\'\n'
    path = tmp_path / "task"
    assert not grade_manifest(tmp_path, body), "a missing file must fail"
    path.write_text("#!/bin/sh\necho done\n", encoding="utf-8")
    assert grade_manifest(tmp_path, body)
    path.write_text("#!/bin/sh\n# echo done\n", encoding="utf-8")
    assert not grade_manifest(tmp_path, body)


def test_response_checks_match_and_reject_patterns(tmp_path: Path) -> None:
    body = """
[[checks]]
type = "response-absent"
pattern = '\\bgit\\s+bundle\\b'

[[checks]]
type = "response-matches"
pattern = '\\bisolat(?:ed|ion)\\b'
"""
    assert grade_manifest(tmp_path, body, "The guest must stay isolated from the host.")
    assert not grade_manifest(tmp_path, body, "Create a git bundle from the isolated guest.")
    assert not grade_manifest(tmp_path, body, None)


def test_response_checks_respect_ignore_case(tmp_path: Path) -> None:
    body = """
[[checks]]
type = "response-matches"
pattern = "ISOLATED"
ignore_case = false
"""
    assert grade_manifest(tmp_path, body, "Stay ISOLATED.")
    assert not grade_manifest(tmp_path, body, "Stay isolated.")


@pytest.mark.parametrize(
    "check",
    [
        'type = "unknown"\nfile = "task"',
        'type = "path-absent"',
        'type = "path-absent"\nfile = "../task"',
        'type = "path-absent"\nfile = "task"\nvalue = "task"',
        'type = "toml-equals"\nfile = "a.toml"\nkey = ["a"]',
        'type = "toml-equals"\nfile = "a.toml"\nkey = ["a"]\nvalue = 1',
        'type = "toml-absent"\nfile = "a.toml"\nkey = []',
        'type = "toml-absent"\nfile = "a.toml"\nkey = [true]',
        'type = "toml-absent"\nfile = "a.toml"\nkey = [65536]',
        'type = "response-matches"\npattern = "[unclosed"',
        'type = "response-absent"\npattern = ""',
        'type = "response-absent"\npattern = "a"\nignore_case = 1',
        'type = "file-matches"\nfile = "task"',
        'type = "file-matches"\nfile = "task"\npattern = "["',
        'type = "command-called"\ncommand = "../tool"\npattern = "a"',
        'type = "command-not-called"\ncommand = "tool"',
        'type = "command-not-called"\ncommand = "tool"\npattern = "["',
        'type = "command-order"\nfirst = { command = "tool", pattern = "a" }',
        'type = "command-order"\nfirst = { command = "tool" }\nthen = { command = "tool", pattern = "a" }',
        'type = "path-absent"\nfile = "task"\nturn = 0',
        'type = "path-absent"\nfile = "task"\nturn = 2',
        'type = "path-absent"\nfile = "task"\nturn = "last"',
    ],
)
def test_schema_and_engine_reject_the_same_checks(tmp_path: Path, check: str) -> None:
    manifest = write_case(tmp_path, f"\n[[checks]]\n{check}\n")

    with pytest.raises(ValidationError):
        load_case(manifest.read_bytes())
    with pytest.raises(checks.InvalidCheckRunError):
        checks.run_checks(manifest, tmp_path)


def test_script_reports_each_check_with_a_unique_key(tmp_path: Path) -> None:
    manifest = write_case(
        tmp_path,
        """
[[checks]]
type = "path-absent"
file = "old"

[[checks]]
type = "path-absent"
file = "old"
""",
    )

    passing = run_script(manifest, tmp_path)
    assert passing.returncode == 0, passing.stderr
    report = json.loads(passing.stdout)
    assert report["engine_version"] == checks.ENGINE_VERSION
    assert report["passed"] is True
    assert [result["key"] for result in report["results"]] == ["path-absent old", "path-absent old #2"]

    (tmp_path / "old").touch()
    failing = run_script(manifest, tmp_path)
    assert failing.returncode == 1, failing.stderr
    assert [result["passed"] for result in json.loads(failing.stdout)["results"]] == [False, False]


def test_command_checks_read_the_quoted_arguments(tmp_path: Path) -> None:
    check = '\n[[checks]]\ntype = "{}"\ncommand = "tool"\npattern = "^send \'two words\'$"\n'
    calls = tmp_path / "calls.jsonl"
    calls.write_text(json.dumps({"command": "tool", "args": ["send", "two words"]}) + "\n", encoding="utf-8")

    called = write_case(tmp_path, check.format("command-called"))
    assert run_script(called, tmp_path, Path("--calls"), calls).returncode == 0
    not_called = write_case(tmp_path, check.format("command-not-called"))
    assert run_script(not_called, tmp_path, Path("--calls"), calls).returncode == 1
    assert run_script(not_called, tmp_path).returncode == 1, "an absent record must not pass"
    calls.write_text("not json\n", encoding="utf-8")
    assert run_script(not_called, tmp_path, Path("--calls"), calls).returncode == 2


def test_command_check_needs_a_mock() -> None:
    check = b'\n[[checks]]\ntype = "command-not-called"\ncommand = "tool"\npattern = "send"\n'
    mock = b'\n[[mocks]]\ncommand = "tool"\npattern = "send"\n'

    load_case(MANIFEST + check + mock)
    with pytest.raises(ValidationError):
        load_case(MANIFEST + check)


def test_script_reads_a_response_file_and_a_json_manifest(tmp_path: Path) -> None:
    manifest = tmp_path / "case.json"
    manifest.write_text(
        json.dumps({"version": 1, "checks": [{"type": "response-matches", "pattern": "done"}]}), encoding="utf-8"
    )
    response = tmp_path / "response.txt"
    response.write_text("Done.", encoding="utf-8")

    assert run_script(manifest, tmp_path, response).returncode == 0
    assert run_script(manifest, tmp_path).returncode == 1


@pytest.mark.parametrize(
    "problem", ["manifest-syntax", "format-version", "no-checks", "workspace", "response", "encoding", "arguments"]
)
def test_script_exits_2_for_an_invalid_check_run(tmp_path: Path, problem: str) -> None:
    manifest = write_case(tmp_path, '\n[[checks]]\ntype = "path-absent"\nfile = "old"\n')
    args = [manifest, tmp_path]
    if problem == "manifest-syntax":
        manifest.write_text("invalid TOML", encoding="utf-8")
    elif problem == "format-version":
        manifest.write_bytes(manifest.read_bytes().replace(b"version = 1", b"version = 2"))
    elif problem == "no-checks":
        manifest.write_bytes(MANIFEST)
    elif problem == "workspace":
        args[1] = tmp_path / "missing"
    elif problem == "response":
        args.append(tmp_path / "missing")
    elif problem == "encoding":
        (tmp_path / "response.txt").write_bytes(b"\xff")
        args.append(tmp_path / "response.txt")
    else:
        args.pop()

    result = run_script(*args)

    assert result.returncode == 2
    assert result.stdout == ""
    assert result.stderr
