"""Decide pass or fail for each check of a portable case.

This module is the only copy of the check logic. It uses only the standard
library and runs on Python 3.11, so that it can run anywhere a case runs.
Do not import pydantic, Inspect AI, or other `dotfiles_eval` modules here.

Usage: python checks.py <manifest> <workspace> [response-file] [--calls <calls-file>] [--turns <directory>]
       [--guest-commands <results-file>]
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
ENGINE_VERSION = 6
CASE_FORMAT_VERSION = 1
COMMAND = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]*")
PATH = re.compile(r"^(?!(?:[^/]+/)*(?:[.]|[.][.]|[.]git)(?:/|$))[.A-Za-z0-9_-]+(?:/[.A-Za-z0-9_-]+)*(?![\s\S])")
MAX_KEY_INDEX = 65535

FIELDS = {
    "toml-equals": {"file", "key", "value"},
    "toml-absent": {"file", "key"},
    "file-executable": {"file"},
    "file-matches": {"file", "pattern"},
    "path-absent": {"file"},
    "response-matches": {"pattern", "ignore_case"},
    "response-absent": {"pattern", "ignore_case"},
    "command-called": {"command", "pattern"},
    "command-not-called": {"command", "pattern"},
    "command-order": {"first", "then"},
    "guest-command": {"run", "pattern"},
}
GUEST_COMMAND = "guest-command"
EACH_TURN = "each"
# Fields that a check can omit. Each check except `guest-command` can have a turn.
OPTIONAL = {"ignore_case", "turn"}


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
    return isinstance(value, str | bool)


def _is_pattern(pattern: object) -> bool:
    if not isinstance(pattern, str) or not pattern:
        return False
    try:
        re.compile(pattern)
    except re.error:
        return False
    return True


def _is_call(value: object) -> bool:
    """Return whether the value selects calls to a command."""
    return (
        isinstance(value, dict)
        and set(value) == {"command", "pattern"}
        and all(VALID[field](value[field]) for field in ("command", "pattern"))
    )


VALID = {
    "file": safe_path,
    "key": lambda key: isinstance(key, list) and bool(key) and all(map(_is_key_part, key)),
    "value": _is_toml_value,
    "pattern": _is_pattern,
    "command": lambda name: isinstance(name, str) and COMMAND.fullmatch(name) is not None,
    "run": lambda run: isinstance(run, list) and bool(run) and all(isinstance(part, str) and part for part in run),
    "first": _is_call,
    "then": _is_call,
    "turn": lambda turn: turn == EACH_TURN or (type(turn) is int and turn >= 1),
    "ignore_case": lambda flag: isinstance(flag, bool),
}


def _turn_count(manifest: dict[str, Any]) -> int:
    turns = manifest.get("turns")
    return len(turns) if isinstance(turns, list) else 1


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
        unknown = fields - FIELDS[kind] - (set() if kind == GUEST_COMMAND else {"turn"})
        missing = FIELDS[kind] - OPTIONAL - fields
        invalid = {field for field in fields - unknown if not VALID[field](check[field])}
        if unknown or missing or invalid:
            names = ", ".join(sorted(unknown | missing | invalid))
            raise InvalidCheckRunError(f"Check {number} ({kind}): unknown, missing, or invalid fields: {names}")
        if isinstance(check.get("turn"), int) and check["turn"] > _turn_count(manifest):
            raise InvalidCheckRunError(f"Check {number} ({kind}): the case has no turn {check['turn']}")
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


def _same_value(actual: object, expected: object) -> bool:
    """Compare TOML values and their types. In Python, `True == 1`, but the TOML values are different."""
    if isinstance(actual, dict) and isinstance(expected, dict):
        return actual.keys() == expected.keys() and all(_same_value(actual[name], expected[name]) for name in expected)
    return type(actual) is type(expected) and actual == expected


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
    text = (workspace / check["file"]).read_bytes().decode("utf-8")
    if kind == "file-matches":
        return re.search(check["pattern"], text, re.MULTILINE) is not None
    found = _lookup(tomllib.loads(text), check["key"])
    return _same_value(found, check["value"]) if kind == "toml-equals" else found is None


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


def _guest_results(path: Path) -> list[dict[str, Any]]:
    """Read the results of the commands that ran in a guest. This module never runs a command itself."""
    results = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    for result in results:
        if (
            not isinstance(result, dict)
            or not VALID["run"](result.get("run"))
            or not isinstance(result.get("exit_code"), int | None)
            or not isinstance(result.get("stdout"), str)
        ):
            raise InvalidCheckRunError("The guest command results have an invalid line")
    return results


def _check_guest_command(check: dict[str, Any], results: list[dict[str, Any]]) -> tuple[bool, str | None]:
    result = next(result for result in results if result["run"] == check["run"])
    if result["exit_code"] is None:
        return False, "the time limit or a kill signal stopped the command"
    if result["exit_code"] != 0:
        return False, f"exit status {result['exit_code']}"
    return re.search(check["pattern"], result["stdout"], re.MULTILINE) is not None, None


@dataclass(frozen=True)
class State:
    """What a check can read: the end of the trial, or one turn."""

    workspace: Path
    response: str | None
    calls: list[tuple[str, str]] | None


def _state(workspace: Path, response: Path | None, calls: Path | None) -> State:
    return State(
        workspace,
        None if response is None else response.read_text(encoding="utf-8"),
        None if calls is None else _calls(calls),
    )


def _turn_state(directory: Path) -> State:
    def existing(name: str) -> Path | None:
        path = directory / name
        return path if path.exists() else None

    return _state(directory / "workspace", existing("response.txt"), existing("calls.jsonl"))


def _matches(selector: dict[str, Any], call: tuple[str, str]) -> bool:
    return call[0] == selector["command"] and re.search(selector["pattern"], call[1]) is not None


def _in_order(check: dict[str, Any], calls: list[tuple[str, str]]) -> tuple[bool, str | None]:
    """Pass if a `first` call comes before the earliest `then` call. No `then` call also passes."""
    for call in calls:
        if _matches(check["first"], call):
            return True, None
        if _matches(check["then"], call):
            return False, f"called too early: {call[0]} {call[1]}"
    return True, None


def _check_calls(check: dict[str, Any], calls: list[tuple[str, str]] | None) -> tuple[bool, str | None]:
    if calls is None:
        return False, "no command calls recorded"
    if "first" in check:
        return _in_order(check, calls)
    found = [call[1] for call in calls if _matches(check, call)]
    passed = bool(found) == (check["type"] == "command-called")
    return passed, f"called: {check['command']} {found[0]}" if found and not passed else None


def _check_response(check: dict[str, Any], response: str | None) -> tuple[bool, str | None]:
    if response is None:
        return False, "no response text recorded"
    flags = re.IGNORECASE if check.get("ignore_case", True) else 0
    matched = re.search(check["pattern"], response, flags) is not None
    return matched == (check["type"] == "response-matches"), None


def _evaluate(check: dict[str, Any], state: State) -> tuple[bool, str | None]:
    if check["type"].startswith("command-"):
        return _check_calls(check, state.calls)
    if check["type"].startswith("response-"):
        return _check_response(check, state.response)
    if not state.workspace.is_dir():
        return False, "no workspace recorded"
    try:
        return _file_check(check, state.workspace), None
    except (OSError, RuntimeError, ValueError) as error:
        return False, str(error)


def _evaluate_turns(check: dict[str, Any], turns: list[State]) -> tuple[bool, str | None]:
    numbers = range(1, len(turns) + 1) if check["turn"] == EACH_TURN else [check["turn"]]
    for number in numbers:
        passed, reason = _evaluate(check, turns[number - 1])
        if not passed:
            return False, f"turn {number}" + (f": {reason}" if reason is not None else "")
    return True, None


def _label(check: dict[str, Any]) -> str:
    if "turn" in check:
        turn = "each turn" if check["turn"] == EACH_TURN else f"turn {check['turn']}"
        return f"{_label({name: value for name, value in check.items() if name != 'turn'})} [{turn}]"
    if "first" in check:
        names = [f"{check[part]['command']} {check[part]['pattern']!r}" for part in ("first", "then")]
        return f"{check['type']} {names[0]} before {names[1]}"
    if "command" in check:
        return f"{check['type']} {check['command']} {check['pattern']!r}"
    if "run" in check:
        return f"{check['type']} {shlex.join(check['run'])} {check['pattern']!r}"
    if "file" not in check:
        return f"{check['type']} {check['pattern']!r}"
    label = f"{check['type']} {check['file']}"
    if "pattern" in check:
        label += f" {check['pattern']!r}"
    if "key" in check:
        label += " " + ".".join(map(str, check["key"]))
    return label


def run_checks(
    manifest: Path,
    workspace: Path,
    response: Path | None = None,
    calls: Path | None = None,
    turns: Path | None = None,
    guest_commands: Path | None = None,
) -> list[Result]:
    """Check the end of a trial and its turns against a case manifest.

    `turns` has one directory for each turn, named `1`, `2`, and so on. Each one can have `workspace/`,
    `response.txt`, and `calls.jsonl`. `guest_commands` has the result of each `guest-command` check.
    """
    try:
        text = manifest.read_bytes().decode("utf-8")
        document = json.loads(text) if manifest.suffix == ".json" else tomllib.loads(text)
        checks = _checks(document)
        root = workspace.resolve(strict=True)
        if not root.is_dir():
            raise InvalidCheckRunError(f"The workspace is not a directory: {workspace}")
        end = _state(root, response, calls)
        guest_results = [] if guest_commands is None else _guest_results(guest_commands)
        ran = [result["run"] for result in guest_results]
        lost = [check["run"] for check in checks if check["type"] == GUEST_COMMAND and check["run"] not in ran]
        if lost:
            raise InvalidCheckRunError(f"No guest result for the command: {shlex.join(lost[0])}")
        states = []
        if any("turn" in check for check in checks):
            if turns is None:
                raise InvalidCheckRunError("A check needs the record of each turn")
            numbers = range(1, _turn_count(document) + 1)
            missing = [str(number) for number in numbers if not (turns / str(number)).is_dir()]
            if missing:
                raise InvalidCheckRunError(f"No record of turn {', '.join(missing)}")
            states = [_turn_state(turns / str(number)) for number in numbers]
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
        if check["type"] == GUEST_COMMAND:
            passed, reason = _check_guest_command(check, guest_results)
        else:
            passed, reason = _evaluate_turns(check, states) if "turn" in check else _evaluate(check, end)
        results.append(Result(key, passed, reason))
    return results


def main(argv: list[str]) -> int:
    """Print the result of each check as JSON and return the exit status."""
    parser = argparse.ArgumentParser(prog="checks.py")
    parser.add_argument("manifest", type=Path)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("response", type=Path, nargs="?")
    parser.add_argument("--calls", type=Path, help="JSON lines with the calls to mocked commands")
    parser.add_argument("--turns", type=Path, help="directory with the record of each turn")
    parser.add_argument("--guest-commands", type=Path, help="JSON lines with the results of commands from a guest")
    args = parser.parse_args(argv)
    try:
        results = run_checks(args.manifest, args.workspace, args.response, args.calls, args.turns, args.guest_commands)
    except Exception as error:  # An unexpected error must not use the exit status of a failed check.
        print(f"Invalid check run: {error}", file=sys.stderr)
        return 2
    passed = all(result.passed for result in results)
    report = {"engine_version": ENGINE_VERSION, "passed": passed, "results": [asdict(result) for result in results]}
    print(json.dumps(report, indent=2))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
