"""Define the strict schema of a portable case manifest.

The check logic is in `dotfiles_eval.checks`.
"""

import json
import re
import sys
import tomllib
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

from dotfiles_eval.checks import CASE_FORMAT_VERSION, COMMAND, MAX_KEY_INDEX, PATH

type RelativePath = Annotated[str, StringConstraints(pattern=PATH)]
type Prompt = Annotated[str, StringConstraints(pattern=r"\S")]
type CommandName = Annotated[str, StringConstraints(pattern=rf"^{COMMAND.pattern}$")]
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


class PatternModel(CaseModel):
    pattern: Annotated[str, StringConstraints(min_length=1)]

    @field_validator("pattern")
    @classmethod
    def _valid_regex(cls, value: str) -> str:
        try:
            re.compile(value)
        except re.error as error:
            raise ValueError(f"invalid regex pattern: {error}") from error
        return value


class ResponseCheck(PatternModel):
    ignore_case: bool = True


class ResponseMatches(ResponseCheck):
    type: Literal["response-matches"]


class ResponseAbsent(ResponseCheck):
    type: Literal["response-absent"]


class CommandCheck(PatternModel):
    command: CommandName


class CommandCalled(CommandCheck):
    type: Literal["command-called"]


class CommandNotCalled(CommandCheck):
    type: Literal["command-not-called"]


class Mock(PatternModel):
    """The set result of a command for the arguments that match the pattern."""

    command: CommandName
    pattern: str = ""
    stdout: str = ""
    exit_code: Annotated[int, Field(ge=0, le=255)] = 0


type Check = Annotated[
    TomlEquals
    | TomlAbsent
    | FileExecutable
    | PathAbsent
    | ResponseMatches
    | ResponseAbsent
    | CommandCalled
    | CommandNotCalled,
    Field(discriminator="type"),
]


class PortableCase(CaseModel):
    version: Annotated[int, Field(ge=CASE_FORMAT_VERSION, le=CASE_FORMAT_VERSION)]
    prompt: Prompt | None = None
    turns: Annotated[list[Prompt], Field(min_length=2)] | None = None
    skill: Skill
    checks: Annotated[list[Check], Field(min_length=1)]
    mocks: list[Mock] = []

    @property
    def prompts(self) -> list[str]:
        """The user turns, in order."""
        return self.turns if self.turns is not None else [self.prompt or ""]

    @model_validator(mode="after")
    def _one_prompt_source(self) -> Self:
        if (self.prompt is None) == (self.turns is None):
            raise ValueError("a case needs either prompt or turns")
        return self

    @model_validator(mode="after")
    def _checked_commands_are_mocked(self) -> Self:
        mocked = {mock.command for mock in self.mocks}
        for check in self.checks:
            if isinstance(check, CommandCheck) and check.command not in mocked:
                raise ValueError(f"a {check.type} check needs a mock for {check.command!r}")
        return self


def load_case(data: bytes) -> PortableCase:
    return PortableCase.model_validate(tomllib.loads(data.decode()))


if __name__ == "__main__":
    if sys.argv[1:] != ["--schema"]:
        print("Usage: python -m dotfiles_eval.schema --schema", file=sys.stderr)
        raise SystemExit(2)
    print(json.dumps(PortableCase.model_json_schema(), indent=2))
