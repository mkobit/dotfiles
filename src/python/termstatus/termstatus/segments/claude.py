from whenever import Instant, TimeDelta

from termstatus.agy.statusline import format_reset_duration
from termstatus.agy.term_colors import fullness_icon, meter_color
from termstatus.layout import Segment, SegmentGenerationResult
from termstatus.payload import (
    ContextWindowInfo,
    StatusLineStdIn,
)
from termstatus.segments.constants import (
    BLUE,
    BOLD,
    BRIGHT_GREEN,
    DIM,
    GREEN,
    MAGENTA,
    ORANGE,
    RED,
    RESET,
    YELLOW,
    get_icon,
)

_USAGE_LINE = 9
_CONTEXT_LINE = 10
_TOKENS_LINE = 11
_DIRECTORY_LINE = 1
# Below this usage, the rounded percentage is too coarse to give the compaction window.
_MIN_PERCENT_FOR_WINDOW = 25
_WINDOW_STEP = 25_000

_BAR_WIDTH = 5
_BAR_FILLED = "▰"
_BAR_EMPTY = "▱"


def _format_tokens_compact(tokens: int) -> str:
    if tokens >= 1_000_000:
        return f"{tokens / 1_000_000:.1f}M".replace(".0M", "M")
    if tokens >= 1000:
        return f"{tokens / 1000:.1f}k".replace(".0k", "k")
    return str(tokens)


def _context_color(remaining_pct: float) -> str:
    if remaining_pct >= 85:
        return BRIGHT_GREEN
    if remaining_pct >= 70:
        return GREEN
    if remaining_pct >= 55:
        return YELLOW
    if remaining_pct >= 30:
        return ORANGE
    return RED


def _make_bar(used_pct: float, color: str) -> str:
    filled_count = round((used_pct / 100.0) * _BAR_WIDTH)
    filled = _BAR_FILLED * filled_count
    empty = _BAR_EMPTY * (_BAR_WIDTH - filled_count)
    return f"{color}{filled}{DIM}{empty}{RESET}"


def _segment(line: int, column: int, text: str) -> SegmentGenerationResult:
    return SegmentGenerationResult(
        line=line, index=column, column=column, generator="internal.claude", segment=Segment(text=text)
    )


def _label(text: str) -> str:
    return f"{DIM}{text}{RESET}"


def _compaction_window(cw: ContextWindowInfo) -> int | None:
    """Claude Code does not send the auto-compact window, so derive it from the usage percentage."""
    used_pct = cw.used_percentage or 0.0
    if used_pct < _MIN_PERCENT_FOR_WINDOW:
        return None
    window = round((cw.total_input_tokens or 0) * 100 / used_pct / _WINDOW_STEP) * _WINDOW_STEP
    if window == 0:
        return None
    return min(window, cw.context_window_size or window)


def format_context_usage(cw: ContextWindowInfo) -> list[SegmentGenerationResult]:
    """Formats the context that remains, the compaction window, and the token counts."""
    used_pct = cw.used_percentage or 0.0
    remaining_pct = 100.0 - used_pct
    color = _context_color(remaining_pct)
    bar = _make_bar(used_pct, color)

    results = [
        _segment(_CONTEXT_LINE, 0, _label("context")),
        _segment(_CONTEXT_LINE, 1, f"{bar} {color}{int(remaining_pct)}% left{RESET}"),
    ]
    if (window := _compaction_window(cw)) is not None:
        results = [
            *results,
            _segment(_CONTEXT_LINE, 2, _label("compacts")),
            _segment(_CONTEXT_LINE, 3, f"~{_format_tokens_compact(window)}"),
        ]
    if (size := cw.context_window_size) is not None and size > 0:
        results = [
            *results,
            _segment(_TOKENS_LINE, 0, _label("tokens")),
            _segment(_TOKENS_LINE, 1, _format_tokens_compact(cw.total_input_tokens or 0)),
            _segment(_TOKENS_LINE, 2, _label("window")),
            _segment(_TOKENS_LINE, 3, _format_tokens_compact(size)),
        ]
    return results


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
        results = [*results, _segment(0, 2, f"{_label('effort')} {payload.effort.level}")]
    return results


def format_session_info(payload: StatusLineStdIn) -> list[SegmentGenerationResult]:
    if not bool(payload.cost.total_duration_ms):
        return []

    elapsed_seconds = payload.cost.total_duration_ms // 1000
    hours, remainder = divmod(elapsed_seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    timer = f"{hours:02d}:{minutes:02d}:{seconds:02d}" if hours > 0 else f"{minutes:02d}:{seconds:02d}"
    return [_segment(_DIRECTORY_LINE, 2, f"{_label('time')}   {timer}")]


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
        reset = format_reset_duration(reset_in)
        value = f"{meter_color(remaining)}{fullness_icon(remaining)} {remaining}%{RESET}"
        limits.append((label, f"{value} {reset}" if reset is not None else value))
    return limits


def format_usage(payload: StatusLineStdIn) -> list[SegmentGenerationResult]:
    """Shows subscription limits. Cost is the fallback for sessions that have no limits."""
    pairs = _format_limits(payload)
    if not pairs and bool(payload.cost.total_cost_usd):
        pairs = [("cost", f"{GREEN}${payload.cost.total_cost_usd:.2f}{RESET}")]
    return [
        segment
        for position, (label, value) in enumerate(pairs)
        for segment in (
            _segment(_USAGE_LINE, position * 2, _label(label)),
            _segment(_USAGE_LINE, position * 2 + 1, value),
        )
    ]
