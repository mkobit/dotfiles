"""Decide pass or fail for each check of a portable case.

This module is the only copy of the check logic. It uses only the standard
library and runs on Python 3.11, so that it can run anywhere a case runs.
Do not import pydantic, Inspect AI, or other `dotfiles_eval` modules here.

Usage: python checks.py <manifest> <workspace> [response-file] [--calls <calls-file>]
Exit status: 0 if all checks pass, 1 if a check fails, 2 if the check run is invalid.
"""

import argparse
import json
import re
import shlex
import stat
import sys
import tomllib
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

# Change this when the same input can give a different result or output shape.
ENGINE_VERSION = 2
CASE_FORMAT_VERSION = 1
COMMAND = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]*")
PATH = re.compile(r"^(?!(?:[^/]+/)*(?:[.]|[.][.]|[.]git)(?:/|$))[.A-Za-z0-9_-]+(?:/[.A-Za-z0-9_-]+)*(?![\s\S])")
MAX_KEY_INDEX = 65535

FIELDS = {
    "toml-equals": {"file", "key", "value"},
    "toml-absent": {"file", "key"},
    "file-executable": {"file"},
    "path-absent": {"file"},
    "response-matches": {"pattern", "ignore_case"},
    "response-absent": {"pattern", "ignore_case"},
    "command-called": {"command", "pattern"},
    "command-not-called": {"command", "pattern"},
}
OPTIONAL = {"ignore_case"}


class InvalidCheckRunError(ValueError):
    """The inputs do not permit a pass or fail decision."""


@dataclass(frozen=True)
class Result:
    """The outcome of one check. The key is unique in its run and stable between runs."""

    key: str
    passed: bool
    reason: str | None = None


def safe_path(value: object) -> bool:
    """Return whether the value is a relative path that stays in its root."""
    return isinstance(value, str) and PATH.fullmatch(value) is not None


def _is_key_part(part: object) -> bool:
    return isinstance(part, str) or (type(part) is int and 0 <= part <= MAX_KEY_INDEX)


def _is_toml_value(value: object) -> bool:
    if isinstance(value, dict):
        return all(isinstance(name, str) and _is_toml_value(item) for name, item in value.items())
    return isinstance(value, str)


def _is_pattern(pattern: object) -> bool:
    if not isinstance(pattern, str) or not pattern:
        return False
    try:
        re.compile(pattern)
    except re.error:
        return False
    return True


VALID = {
    "file": safe_path,
    "key": lambda key: isinstance(key, list) and bool(key) and all(map(_is_key_part, key)),
    "value": _is_toml_value,
    "pattern": _is_pattern,
    "command": lambda name: isinstance(name, str) and COMMAND.fullmatch(name) is not None,
    "ignore_case": lambda flag: isinstance(flag, bool),
}


def _checks(manifest: object) -> list[dict[str, Any]]:
    """Return the checks of a manifest, or raise if the engine cannot decide all of them."""
    if not isinstance(manifest, dict):
        raise InvalidCheckRunError("The manifest must be a table")
    version = manifest.get("version")
    if type(version) is not int or version != CASE_FORMAT_VERSION:
        raise InvalidCheckRunError(f"Unsupported case format version: {version!r}")
    checks = manifest.get("checks")
    if not isinstance(checks, list) or not checks:
        raise InvalidCheckRunError("The manifest needs one or more checks")
    for number, check in enumerate(checks, 1):
        kind = check.get("type") if isinstance(check, dict) else None
        if not isinstance(kind, str) or kind not in FIELDS:
            raise InvalidCheckRunError(f"Check {number}: unsupported check type {kind!r}")
        fields = set(check) - {"type"}
        unknown = fields - FIELDS[kind]
        missing = FIELDS[kind] - OPTIONAL - fields
        invalid = {field for field in fields - unknown if not VALID[field](check[field])}
        if unknown or missing or invalid:
            names = ", ".join(sorted(unknown | missing | invalid))
            raise InvalidCheckRunError(f"Check {number} ({kind}): unknown, missing, or invalid fields: {names}")
    return checks


def _lookup(value: object, key: list[str | int]) -> object:
    for part in key:
        if isinstance(value, dict) and isinstance(part, str):
            value = value.get(part)
        elif isinstance(value, list) and isinstance(part, int) and part < len(value):
            value = value[part]
        else:
            return None
    return value


def _entry_mode(workspace: Path, file: str) -> int | None:
    """Read the entry mode without following symlinks in the relative path."""
    parts = Path(file).parts
    path = workspace
    try:
        for part in parts[:-1]:
            path /= part
            if not stat.S_ISDIR(path.lstat().st_mode):
                raise ValueError("expected an unlinked parent directory inside the workspace")
        return (path / parts[-1]).lstat().st_mode
    except FileNotFoundError:
        return None


def _file_check(check: dict[str, Any], workspace: Path) -> bool:
    kind = check["type"]
    mode = _entry_mode(workspace, check["file"])
    if kind == "path-absent":
        return mode is None
    if mode is None or not stat.S_ISREG(mode):
        raise ValueError("expected a regular file inside the workspace")
    if kind == "file-executable":
        return bool(mode & (stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH))
    document = tomllib.loads((workspace / check["file"]).read_bytes().decode("utf-8"))
    return _lookup(document, check["key"]) == (check["value"] if kind == "toml-equals" else None)


def _calls(path: Path) -> list[tuple[str, str]]:
    """Read the name and the shell-quoted arguments of each call to a mocked command."""
    calls = []
    for line in path.read_text(encoding="utf-8").splitlines():
        call = json.loads(line)
        if not isinstance(call, dict) or not isinstance(call.get("command"), str):
            raise InvalidCheckRunError("The calls file has an invalid line")
        args = call.get("args")
        if not isinstance(args, list) or not all(isinstance(arg, str) for arg in args):
            raise InvalidCheckRunError("The calls file has an invalid line")
        calls.append((call["command"], shlex.join(args)))
    return calls


def _evaluate(
    check: dict[str, Any], workspace: Path, response_text: str | None, calls: list[tuple[str, str]] | None
) -> tuple[bool, str | None]:
    if "command" in check:
        if calls is None:
            return False, "no command calls recorded"
        found = [args for name, args in calls if name == check["command"] and re.search(check["pattern"], args)]
        passed = bool(found) == (check["type"] == "command-called")
        return passed, f"called: {check['command']} {found[0]}" if found and not passed else None
    if "pattern" in check:
        if response_text is None:
            return False, "no response text recorded"
        flags = re.IGNORECASE if check.get("ignore_case", True) else 0
        matched = re.search(check["pattern"], response_text, flags) is not None
        return matched == (check["type"] == "response-matches"), None
    try:
        return _file_check(check, workspace), None
    except (OSError, RuntimeError, ValueError) as error:
        return False, str(error)


def _label(check: dict[str, Any]) -> str:
    if "command" in check:
        return f"{check['type']} {check['command']} {check['pattern']!r}"
    if "pattern" in check:
        return f"{check['type']} {check['pattern']!r}"
    label = f"{check['type']} {check['file']}"
    if "key" in check:
        label += " " + ".".join(map(str, check["key"]))
    return label


def run_checks(
    manifest: Path, workspace: Path, response: Path | None = None, calls: Path | None = None
) -> list[Result]:
    """Check a final workspace, response text, and calls to mocked commands against a case manifest."""
    try:
        text = manifest.read_bytes().decode("utf-8")
        checks = _checks(json.loads(text) if manifest.suffix == ".json" else tomllib.loads(text))
        response_text = None if response is None else response.read_text(encoding="utf-8")
        recorded = None if calls is None else _calls(calls)
        root = workspace.resolve(strict=True)
        if not root.is_dir():
            raise InvalidCheckRunError(f"The workspace is not a directory: {workspace}")
    except InvalidCheckRunError:
        raise
    except (OSError, RuntimeError, ValueError) as error:
        raise InvalidCheckRunError(str(error)) from error
    results: list[Result] = []
    keys: set[str] = set()
    for check in checks:
        label = key = _label(check)
        number = 1
        while key in keys:
            number += 1
            key = f"{label} #{number}"
        keys.add(key)
        passed, reason = _evaluate(check, root, response_text, recorded)
        results.append(Result(key, passed, reason))
    return results


def main(argv: list[str]) -> int:
    """Print the result of each check as JSON and return the exit status."""
    parser = argparse.ArgumentParser(prog="checks.py")
    parser.add_argument("manifest", type=Path)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("response", type=Path, nargs="?")
    parser.add_argument("--calls", type=Path, help="JSON lines with the calls to mocked commands")
    args = parser.parse_args(argv)
    try:
        results = run_checks(args.manifest, args.workspace, args.response, args.calls)
    except Exception as error:  # An unexpected error must not use the exit status of a failed check.
        print(f"Invalid check run: {error}", file=sys.stderr)
        return 2
    passed = all(result.passed for result in results)
    report = {"engine_version": ENGINE_VERSION, "passed": passed, "results": [asdict(result) for result in results]}
    print(json.dumps(report, indent=2))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
