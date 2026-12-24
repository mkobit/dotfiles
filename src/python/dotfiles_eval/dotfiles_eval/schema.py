"""Define the strict schema of a portable case manifest.

The check logic is in `dotfiles_eval.checks`.
"""

import json
import re
import sys
import tomllib
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from dotfiles_eval.checks import CASE_FORMAT_VERSION, MAX_KEY_INDEX, PATH

type RelativePath = Annotated[str, StringConstraints(pattern=PATH)]
type TomlValue = str | dict[str, TomlValue]
type KeyPart = str | Annotated[int, Field(ge=0, le=MAX_KEY_INDEX)]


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
    version: Annotated[int, Field(ge=CASE_FORMAT_VERSION, le=CASE_FORMAT_VERSION)]
    prompt: Annotated[str, StringConstraints(pattern=r"\S")]
    skill: Skill
    checks: Annotated[list[Check], Field(min_length=1)]


def load_case(data: bytes) -> PortableCase:
    return PortableCase.model_validate(tomllib.loads(data.decode()))


if __name__ == "__main__":
    if sys.argv[1:] != ["--schema"]:
        print("Usage: python -m dotfiles_eval.schema --schema", file=sys.stderr)
        raise SystemExit(2)
    print(json.dumps(PortableCase.model_json_schema(), indent=2))
