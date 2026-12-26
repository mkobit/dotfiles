"""Find that an account has no more usage. A new trial then fails the same way until the limit resets."""

import re

# Codex reports only a message, with a straight or a curly apostrophe. These are the messages of its usage and spend limits:
# https://github.com/openai/codex/blob/rust-v0.179.0/codex-rs/protocol/src/error.rs
CODEX_LIMIT = re.compile(
    r"You['\u2019]ve hit your usage limit|Your workspace is out of credits|You hit your spend cap"
    r"|Quota exceeded\. Check your plan|To use Codex with your ChatGPT plan, upgrade"
    r"|Your API (?:key|project|organization) has reached its spend limit"
)
CODEX_RESET = re.compile(r"\btry again at ([^()]+?)\.(?:$| \()", re.IGNORECASE)
# A short server throttle has other messages, so it stays a normal runner error:
# https://code.claude.com/docs/en/errors#usage-limits
CLAUDE_LIMIT = re.compile(
    r"You['\u2019]ve hit your |Credit balance is too low|Usage credits ran out|.*\bout of usage credits\b",
    re.IGNORECASE,
)
CLAUDE_RESET = re.compile(r"\bresets ([^\n\u00b7]+)")


class UsageLimitError(RuntimeError):
    """The account has no more usage, so more trials cannot run now."""

    def __init__(self, message: str, reset: str | None = None) -> None:
        super().__init__(message)
        # The text of the agent. It is in the time zone of the place where the agent runs.
        self.reset = reset


def raise_codex_limit(failures: list[str]) -> None:
    for message in failures:
        if CODEX_LIMIT.match(message) is not None:
            raise UsageLimitError(message, _first(CODEX_RESET, message))


def raise_claude_limit(message: str, *, credits_required: bool) -> None:
    """`credits_required` means that the session cannot continue. Another rejection can be about one request only."""
    if credits_required or CLAUDE_LIMIT.match(message) is not None:
        raise UsageLimitError(message, _first(CLAUDE_RESET, message))


def limit_behind(error: BaseException | None) -> UsageLimitError | None:
    """Find the limit also when the cleanup after it raised another error."""
    while error is not None:
        if isinstance(error, UsageLimitError):
            return error
        error = error.__cause__ or error.__context__
    return None


def _first(pattern: re.Pattern[str], message: str) -> str | None:
    found = pattern.search(message)
    return None if found is None else found[1].strip()
