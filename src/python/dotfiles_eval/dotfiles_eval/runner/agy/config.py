"""Configuration types and CLI argument builder for Antigravity CLI."""

from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict


class Effort(StrEnum):
    """Reasoning effort levels accepted by `agy --effort`."""

    NONE = "none"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    XHIGH = "xhigh"
    MAX = "max"


class OutputFormat(StrEnum):
    """Output formats accepted by `agy --output-format`."""

    TEXT = "text"
    JSON = "json"
    STREAM_JSON = "stream-json"


class Mode(StrEnum):
    """Execution modes accepted by `agy --mode`."""

    ACCEPT_EDITS = "accept-edits"
    AUTO = "auto"
    PLAN = "plan"


class Config(BaseModel):
    """Validated options for one non-interactive `agy` trial run."""

    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    model: str | None = None
    effort: Effort | None = None
    output_format: OutputFormat = OutputFormat.STREAM_JSON
    sandbox: bool = True
    disable_slash_commands: bool = True
    print_timeout: str | None = "600s"
    mode: Mode | None = None
    settings: dict[str, Any] | Path | None = None

    def to_args(self) -> list[str]:
        """Build the `agy` CLI flags for this configuration."""
        args: list[str] = ["--output-format", self.output_format.value]
        if self.sandbox:
            args.append("--sandbox")
        if self.disable_slash_commands:
            args.append("--disable-slash-commands")
        if self.model is not None:
            args.extend(["--model", self.model])
        if self.effort is not None:
            args.extend(["--effort", self.effort.value])
        if self.mode is not None:
            args.extend(["--mode", self.mode.value])
        if self.print_timeout is not None:
            args.extend(["--print-timeout", self.print_timeout])
        if self.settings is not None:
            value = str(self.settings) if isinstance(self.settings, Path) else None
            if value is None:
                import json  # noqa: PLC0415

                value = json.dumps(self.settings)
            args.extend(["--settings", value])
        return args
