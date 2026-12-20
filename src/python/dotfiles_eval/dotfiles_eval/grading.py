"""Check a final workspace against a portable case."""

import json
import re
import stat
import sys
import tomllib
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

PATH = re.compile(r"^(?!(?:[^/]+/)*(?:[.]|[.][.]|[.]git)(?:/|$))[.A-Za-z0-9_-]+(?:/[.A-Za-z0-9_-]+)*(?![\s\S])")
type RelativePath = Annotated[str, StringConstraints(pattern=PATH)]
type TomlValue = str | dict[str, TomlValue]
type KeyPart = str | Annotated[int, Field(ge=0, le=65535)]


def safe_path(value: object) -> bool:
    return isinstance(value, str) and PATH.fullmatch(value) is not None


class CaseModel(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class Skill(CaseModel):
    name: Annotated[str, StringConstraints(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")]
    source: RelativePath


class TomlCheck(CaseModel):
    file: RelativePath
    key: Annotated[list[KeyPart], Field(min_length=1)]


class TomlEquals(TomlCheck):
    type: Literal["toml-equals"]
    value: TomlValue


class TomlAbsent(TomlCheck):
    type: Literal["toml-absent"]


class FileExecutable(CaseModel):
    type: Literal["file-executable"]
    file: RelativePath


class PathAbsent(CaseModel):
    type: Literal["path-absent"]
    file: RelativePath


class ResponseCheck(CaseModel):
    pattern: Annotated[str, StringConstraints(min_length=1)]
    ignore_case: bool = True

    @field_validator("pattern")
    @classmethod
    def _valid_regex(cls, value: str) -> str:
        try:
            re.compile(value)
        except re.error as error:
            raise ValueError(f"invalid regex pattern: {error}") from error
        return value


class ResponseMatches(ResponseCheck):
    type: Literal["response-matches"]


class ResponseAbsent(ResponseCheck):
    type: Literal["response-absent"]


type Check = Annotated[
    TomlEquals | TomlAbsent | FileExecutable | PathAbsent | ResponseMatches | ResponseAbsent,
    Field(discriminator="type"),
]


class PortableCase(CaseModel):
    version: Annotated[int, Field(ge=1, le=1)]
    prompt: Annotated[str, StringConstraints(pattern=r"\S")]
    skill: Skill
    checks: Annotated[list[Check], Field(min_length=1)]


def load_case(data: bytes) -> PortableCase:
    return PortableCase.model_validate(tomllib.loads(data.decode()))


def lookup(value: object, key: list[KeyPart]) -> object:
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


def _grade_response_check(check: ResponseMatches | ResponseAbsent, response_text: str | None) -> tuple[bool, str]:
    label = f"{check.type} {check.pattern!r}"
    if response_text is None:
        return False, f"{label} (no response text recorded)"
    flags = re.IGNORECASE if check.ignore_case else 0
    matched = re.search(check.pattern, response_text, flags) is not None
    ok = matched if isinstance(check, ResponseMatches) else not matched
    return ok, label


def grade(workspace: Path, checks: list[Check], *, response_text: str | None = None) -> bool:
    passed = True
    for check in checks:
        if isinstance(check, (ResponseMatches, ResponseAbsent)):
            ok, label = _grade_response_check(check, response_text)
            print(f"{'Pass' if ok else 'Fail'}: {label}")
            passed &= ok
            continue
        label = f"{check.type} {check.file}"
        if isinstance(check, TomlCheck):
            label += " " + ".".join(map(str, check.key))
        try:
            mode = _entry_mode(workspace, check.file)
            if isinstance(check, PathAbsent):
                ok = mode is None
            elif mode is None or not stat.S_ISREG(mode):
                raise ValueError("expected a regular file inside the workspace")
            elif isinstance(check, FileExecutable):
                ok = bool(mode & (stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH))
            else:
                document = tomllib.loads((workspace / check.file).read_bytes().decode("utf-8"))
                expected = check.value if isinstance(check, TomlEquals) else None
                ok = lookup(document, check.key) == expected
        except (OSError, RuntimeError, ValueError) as error:
            ok = False
            label += f" ({error})"
        print(f"{'Pass' if ok else 'Fail'}: {label}")
        passed &= ok
    return passed


if __name__ == "__main__":
    if sys.argv[1:] == ["--schema"]:
        print(json.dumps(PortableCase.model_json_schema(), indent=2))
        raise SystemExit(0)
    try:
        if len(sys.argv) not in (3, 4):
            raise ValueError("Usage: grading.py <manifest> <workspace> [response-file]")
        manifest, workspace = Path(sys.argv[1]), Path(sys.argv[2])
        response_text = Path(sys.argv[3]).read_text(encoding="utf-8") if len(sys.argv) == 4 else None
        data = manifest.read_bytes()
        case = PortableCase.model_validate_json(data) if manifest.suffix == ".json" else load_case(data)
    except (OSError, ValueError) as error:
        print(error, file=sys.stderr)
        raise SystemExit(2) from error
    raise SystemExit(0 if grade(workspace.resolve(), case.checks, response_text=response_text) else 1)
