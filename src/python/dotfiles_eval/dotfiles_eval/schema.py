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
type TomlValue = str | bool | dict[str, TomlValue]
type KeyPart = str | Annotated[int, Field(ge=0, le=MAX_KEY_INDEX)]


class CaseModel(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class Skill(CaseModel):
    name: Annotated[str, StringConstraints(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")]
    source: RelativePath


class TurnCheck(CaseModel):
    """A check of the end state, or of one turn or each turn if `turn` is set."""

    turn: Annotated[int, Field(ge=1)] | Literal["each"] | None = None


class TomlCheck(TurnCheck):
    file: RelativePath
    key: Annotated[list[KeyPart], Field(min_length=1)]


class TomlEquals(TomlCheck):
    type: Literal["toml-equals"]
    value: TomlValue


class TomlAbsent(TomlCheck):
    type: Literal["toml-absent"]


class FileExecutable(TurnCheck):
    type: Literal["file-executable"]
    file: RelativePath


class PathAbsent(TurnCheck):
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


class FileMatches(PatternModel, TurnCheck):
    type: Literal["file-matches"]
    file: RelativePath


class ResponseCheck(PatternModel, TurnCheck):
    ignore_case: bool = True


class ResponseMatches(ResponseCheck):
    type: Literal["response-matches"]


class ResponseAbsent(ResponseCheck):
    type: Literal["response-absent"]


class GuestCommand(PatternModel):
    """A command that runs on a copy of the final workspace, in a guest with no login and no network."""

    type: Literal["guest-command"]
    run: Annotated[list[Annotated[str, StringConstraints(min_length=1)]], Field(min_length=1)]
    # Only the end state has a guest for commands.
    turn: None = None


class CallSelector(PatternModel):
    command: CommandName


class CommandCheck(CallSelector, TurnCheck):
    pass


class CommandCalled(CommandCheck):
    type: Literal["command-called"]


class CommandNotCalled(CommandCheck):
    type: Literal["command-not-called"]


class CommandOrder(TurnCheck):
    type: Literal["command-order"]
    first: CallSelector
    then: CallSelector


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
    | FileMatches
    | PathAbsent
    | ResponseMatches
    | ResponseAbsent
    | CommandCalled
    | CommandNotCalled
    | CommandOrder
    | GuestCommand,
    Field(discriminator="type"),
]


class PortableCase(CaseModel):
    version: Annotated[int, Field(ge=CASE_FORMAT_VERSION, le=CASE_FORMAT_VERSION)]
    prompt: Prompt | None = None
    turns: Annotated[list[Prompt], Field(min_length=2)] | None = None
    skill: Skill
    # Other skills that the agent can select. They are staged beside `skill` in each arm.
    alternatives: list[Skill] = []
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
    def _skill_names_are_unique(self) -> Self:
        names = [skill.name for skill in (self.skill, *self.alternatives)]
        if len(names) != len(set(names)):
            raise ValueError("the skill and its alternatives need different names")
        return self

    @model_validator(mode="after")
    def _checked_turns_exist(self) -> Self:
        for check in self.checks:
            if isinstance(check.turn, int) and check.turn > len(self.prompts):
                raise ValueError(f"a {check.type} check needs turn {check.turn}, but the case does not have it")
        return self

    @property
    def guest_commands(self) -> list[list[str]]:
        """The commands to run in a guest, in order. Checks of the same command share one run."""
        runs = [check.run for check in self.checks if isinstance(check, GuestCommand)]
        return [run for number, run in enumerate(runs) if run not in runs[:number]]

    @property
    def needs_snapshots(self) -> bool:
        """Whether a check reads the files after a turn that is not the last one."""
        files = TomlCheck | FileExecutable | FileMatches | PathAbsent
        return any(isinstance(check, files) and check.turn for check in self.checks)

    @model_validator(mode="after")
    def _checked_commands_are_mocked(self) -> Self:
        mocked = {mock.command for mock in self.mocks}
        for check in self.checks:
            selectors = [check] if isinstance(check, CallSelector) else []
            if isinstance(check, CommandOrder):
                selectors = [check.first, check.then]
            for selector in selectors:
                if selector.command not in mocked:
                    raise ValueError(f"a {check.type} check needs a mock for {selector.command!r}")
        return self


def load_case(data: bytes) -> PortableCase:
    return PortableCase.model_validate(tomllib.loads(data.decode()))


if __name__ == "__main__":
    if sys.argv[1:] != ["--schema"]:
        print("Usage: python -m dotfiles_eval.schema --schema", file=sys.stderr)
        raise SystemExit(2)
    print(json.dumps(PortableCase.model_json_schema(), indent=2))
