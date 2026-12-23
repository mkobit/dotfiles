from whenever import Instant, TimeDelta

from termstatus.agy.statusline import format_reset_duration
from termstatus.agy.term_colors import fullness_icon, meter_color
from termstatus.layout import Segment, SegmentGenerationResult
from termstatus.payload import (
    ContextWindowInfo,
    StatusLineStdIn,
)
from termstatus.segments.constants import (
    AMBER,
    BLUE,
    BOLD,
    DIM,
    GREEN,
    MAGENTA,
    ORANGE,
    RED,
    RESET,
    get_icon,
)

_USAGE_LINE = 9
_CONTEXT_LINE = 10


def _format_tokens_compact(tokens: int) -> str:
    if tokens >= 1_000_000:
        return f"{tokens / 1_000_000:.1f}M".replace(".0M", "M")
    if tokens >= 1000:
        return f"{tokens / 1000:.1f}k".replace(".0k", "k")
    return str(tokens)


def _segment(line: int, column: int, text: str) -> SegmentGenerationResult:
    return SegmentGenerationResult(
        line=line, index=column, column=column, generator="internal.claude", segment=Segment(text=text)
    )


def _label(text: str) -> str:
    return f"{DIM}{text}{RESET}"


def format_context_usage(cw: ContextWindowInfo) -> list[SegmentGenerationResult]:
    """Formats the percentage of context that remains and the number of tokens in use."""
    remaining_pct = 100.0 - (cw.used_percentage or 0.0)
    meter = f"{meter_color(remaining_pct)}{fullness_icon(remaining_pct)} {int(remaining_pct)}%{RESET}"
    if bool(cw.total_input_tokens):
        meter = f"{meter} {meter_color(remaining_pct)}{_format_tokens_compact(cw.total_input_tokens)}{RESET}"
    return [
        _segment(_CONTEXT_LINE, 0, _label(get_icon("context"))),
        _segment(_CONTEXT_LINE, 1, meter),
    ]


_EFFORT_COLORS = {"low": DIM, "medium": GREEN, "high": MAGENTA, "xhigh": ORANGE, "max": RED}


def _effort_color(level: str) -> str:
    return _EFFORT_COLORS.get(level, DIM)


def format_model_info(payload: StatusLineStdIn) -> list[SegmentGenerationResult]:
    results = [
        _segment(0, 0, get_icon("robot")),
        _segment(0, 1, f"{BLUE}{BOLD}{payload.model.display_name}{RESET}"),
    ]
    if bool(payload.agent.name):
        results = [
            *results,
            SegmentGenerationResult(
                line=0,
                index=10,
                column=1,
                generator="internal.claude",
                segment=Segment(text=f"{MAGENTA}@{payload.agent.name}{RESET}"),
            ),
        ]
    if bool(payload.effort.level):
        results = [
            *results,
            _segment(0, 1, f"{_effort_color(payload.effort.level)}{get_icon('effort')}{RESET} {payload.effort.level}"),
        ]
    if bool(payload.fast_mode):
        results = [*results, _segment(0, 1, f"{AMBER}{get_icon('fast')} fast{RESET}")]
    return results


def format_session_info(payload: StatusLineStdIn) -> list[SegmentGenerationResult]:
    if not bool(payload.cost.total_duration_ms):
        return []

    elapsed_seconds = payload.cost.total_duration_ms // 1000
    hours, remainder = divmod(elapsed_seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    timer = f"{hours:02d}:{minutes:02d}:{seconds:02d}" if hours > 0 else f"{minutes:02d}:{seconds:02d}"
    return [
        SegmentGenerationResult(
            line=0,
            index=20,
            column=1,
            generator="internal.claude",
            segment=Segment(text=f"{_label(get_icon('time'))} {timer}"),
        )
    ]


def _format_limits(payload: StatusLineStdIn) -> list[tuple[str, str]]:
    if payload.rate_limits is None:
        return []
    limits: list[tuple[str, str]] = []
    for label, window in (("5h", payload.rate_limits.five_hour), ("7d", payload.rate_limits.seven_day)):
        if window is None or window.used_percentage is None:
            continue
        remaining = max(0, min(100, round(100 - window.used_percentage)))
        reset_in = (
            TimeDelta(seconds=window.resets_at - Instant.now().timestamp()) if window.resets_at is not None else None
        )
        reset = format_reset_duration(reset_in, meter_color(remaining))
        value = f"{meter_color(remaining)}{fullness_icon(remaining)} {remaining}%{RESET}"
        limits.append((label, f"{value} {reset}" if reset is not None else value))
    return limits


def format_usage(payload: StatusLineStdIn) -> list[SegmentGenerationResult]:
    """Shows subscription limits. Cost is the fallback for sessions that have no limits."""
    pairs = _format_limits(payload)
    if not pairs and bool(payload.cost.total_cost_usd):
        pairs = [(get_icon("spend"), f"{GREEN}${payload.cost.total_cost_usd:.2f}{RESET}")]
    return [
        segment
        for position, (label, value) in enumerate(pairs)
        for segment in (
            _segment(_USAGE_LINE, position * 2, _label(label)),
            _segment(_USAGE_LINE, position * 2 + 1, value),
        )
    ]
