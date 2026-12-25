"""One user turn of a trial, as an adapter gets it."""

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from dotfiles_eval.record import Tokens, TurnRecord


class Effort(StrEnum):
    """Reasoning effort levels. A CLI or a model can permit fewer."""

    NONE = "none"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    XHIGH = "xhigh"
    MAX = "max"


@dataclass(frozen=True)
class ModelChoice:
    """What the user selected. `None` uses the default of the agent."""

    model: str | None = None
    effort: Effort | None = None


AGENT_DEFAULT = ModelChoice()


@dataclass(frozen=True)
class Turn:
    prompt: str
    # The directory of the trial. It has `workspace/` and gets the output files.
    trial_dir: Path
    number: int = 1
    # The agent must keep its session on disk, because a later turn resumes it.
    keep_session: bool = False
    # The session to resume. `None` starts a new one.
    session_id: str | None = None
    # The tokens of all earlier turns.
    used: Tokens | None = None
    choice: ModelChoice = AGENT_DEFAULT

    @property
    def workspace(self) -> Path:
        return self.trial_dir / "workspace"

    def log_name(self, name: str) -> str:
        """Name the output files. The first turn uses the plain name."""
        return name if self.number == 1 else f"{name}.turn-{self.number}"

    def remove_earlier_tokens(self, record: TurnRecord) -> None:
        """Correct the count of an agent that reports the total of a resumed session."""
        if self.used is not None and record.tokens is not None:
            record.tokens = record.tokens.minus(self.used)
