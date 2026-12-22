import math
import re
import unicodedata
from collections.abc import Sequence
from pathlib import Path
from re import Pattern
from typing import Final

from rich.console import Console, Group, RenderableType
from rich.panel import Panel
from rich.table import Table
from rich.text import Text
from whenever import TimeDelta

from termstatus.agy.protocol import AgyPayload, Quota
from termstatus.agy.term_colors import (
    _STATE_COLORS,
    fullness_icon,
    get_icon,
    meter_color,
    state_icon,
)
from termstatus.git_status import VcsState
from termstatus.segments.constants import (
    AMBER,
    BLUE,
    BOLD,
    CYAN,
    DIM,
    GREEN,
    MAGENTA,
    RED,
    RESET,
    SKY_BLUE,
    YELLOW,
    use_icons,
)
from termstatus.segments.constants import (
    get_icon as label_icon,
)
from termstatus.terminal_text import normalized_text

_ANSI_ESCAPE: Final[Pattern[str]] = re.compile(r"(?:\x1b\[[0-9;]*m|\x1b]8;[^;]*;.*?(?:\x1b\\|\x07))")

_GAP_WIDTH: Final[int] = 1
_ICON_GAP: Final[int] = 2
_ITEM_GAP: Final[str] = "   "
# One border column and two padding columns on each side.
_BORDER_WIDTH: Final[int] = 6
_MIN_BORDERED_WIDTH: Final[int] = 30


def strip_ansi(value: str) -> str:
    return _ANSI_ESCAPE.sub("", value)


def display_width(value: str) -> int:
    return sum(
        0 if unicodedata.combining(char) else 2 if unicodedata.east_asian_width(char) in {"W", "F"} else 1
        for char in strip_ansi(value)
    )


def _fish_abbrev(segment: str) -> str:
    if segment.startswith(".") and len(segment) > 2:
        return segment[:2]
    return segment[:1]


def _join_path(prefix: str, parts: Sequence[str]) -> str:
    if prefix == "~":
        return f"~/{'/'.join(parts)}" if parts else "~"
    if prefix == "/":
        return f"/{'/'.join(parts)}" if parts else "/"
    return "/".join(parts)


def _shorten_parts(prefix: str, parts: Sequence[str], max_width: int | None) -> str:
    full = _join_path(prefix, parts)
    if max_width is None:
        return _join_path(prefix, ["…", parts[-2], parts[-1]]) if len(parts) > 3 else full

    if display_width(full) <= max_width:
        return full

    # Fish-style progressive shortening of leading segments while keeping trailing segments readable.
    for shorten_count in range(1, len(parts)):
        candidate = _join_path(prefix, [*(_fish_abbrev(p) for p in parts[:shorten_count]), *parts[shorten_count:]])
        if display_width(candidate) <= max_width:
            return candidate

    if len(parts) >= 3:
        two_leaf = _join_path(prefix, ["…", parts[-2], parts[-1]])
        return two_leaf if display_width(two_leaf) <= max_width else _join_path(prefix, ["…", parts[-1]])

    return _join_path(prefix, [_fish_abbrev(parts[0]), parts[1]]) if len(parts) == 2 else full


def shorten_path(cwd: str, max_width: int | None = None) -> str:
    try:
        home = str(Path.home())
    except Exception:
        home = ""
    try:
        if home and cwd == home:
            return "~"
        if home and cwd.startswith(home + "/"):
            prefix = "~"
            parts = [p for p in cwd[len(home) + 1 :].split("/") if p]
        elif cwd.startswith("/"):
            prefix = "/"
            parts = [p for p in cwd.split("/") if p]
        else:
            return cwd

        return _shorten_parts(prefix, parts, max_width) if parts else prefix
    except Exception:
        return cwd


def _format_meter(remaining: int) -> str:
    return f"{remaining}%"


def _format_cost(cost: float) -> str:
    try:
        if not math.isfinite(cost):
            return "$0.00"
        if cost < 0.001:
            return "<$0.001" if cost > 0 else "$0.00"
        return f"${cost:.3f}" if cost < 0.0095 else f"${cost:.2f}"
    except TypeError, ValueError:
        return "$0.00"


def _model_name(model: str | None, effort: str | None) -> str | None:
    return (
        re.sub(rf"\s*\({re.escape(effort)}\)$", "", model, flags=re.IGNORECASE)
        if model is not None and effort is not None
        else model
    )


def _github_url(remote: str | None) -> str | None:
    if remote is None:
        return None
    match = re.fullmatch(
        r"(?:git@github\.com:|ssh://git@github\.com/|https?://github\.com/|git://github\.com/)([^/:\s]+/[^/\s]+?)(?:\.git)?/?",
        remote.strip(),
    )
    return f"https://github.com/{match.group(1)}" if match else None


def git_branch(vcs: VcsState) -> str | None:
    if not vcs.is_repo:
        return None
    url = _github_url(vcs.origin_url)
    if (branch := normalized_text(vcs.branch)) is not None:
        branch_link = f"\033]8;;{url}\033\\{branch}\033]8;;\033\\" if url is not None else branch
        upstream = normalized_text(vcs.upstream)
        if upstream is not None and upstream.partition("/")[2] != branch:
            remote_link = f"\033]8;;{url}\033\\{upstream}\033]8;;\033\\" if url is not None else upstream
            pair_text = (
                f"{DIM}<{RESET}{MAGENTA}{branch_link}{RESET} {DIM}→{RESET} {CYAN}{remote_link}{RESET}{DIM}>{RESET}"
            )
        else:
            pair_text = f"{MAGENTA}{branch_link}{RESET}"
    elif (commit := normalized_text(vcs.commit)) is not None:
        short_hash = commit[:7]
        commit_url = f"{url}/commit/{commit}" if url is not None else None
        linked_hash = f"\033]8;;{commit_url}\033\\{short_hash}\033]8;;\033\\" if commit_url is not None else short_hash
        pair_text = f"{YELLOW}(detached@{linked_hash}){RESET}"
    else:
        pair_text = f"{YELLOW}(detached){RESET}"

    status_items: list[str] = []
    if vcs.rebase:
        status_items.append(f"{YELLOW}REBASE{RESET}")
    if vcs.dirty or vcs.staged:
        status_items.append(f"{YELLOW}!{RESET}")
    if vcs.untracked:
        status_items.append(f"{CYAN}?{RESET}")
    if vcs.ahead:
        status_items.append(f"{CYAN}↑{vcs.ahead}{RESET}")
    if vcs.behind:
        status_items.append(f"{RED}↓{vcs.behind}{RESET}")
    if not status_items:
        clean_icon = get_icon("clean") or "✓"
        status_items.append(f"{GREEN}{clean_icon}{RESET}")

    bracketed = f" {DIM}[{RESET}{' '.join(status_items)}{DIM}]{RESET}"
    return f"{pair_text}{bracketed}"


_VIM_MODES: Final[dict[str, tuple[str, str]]] = {
    "insert": ("I", GREEN),
    "i": ("I", GREEN),
    "normal": ("N", CYAN),
    "n": ("N", CYAN),
    "visual": ("V", MAGENTA),
    "v": ("V", MAGENTA),
    "v-line": ("V", MAGENTA),
    "v-block": ("V", MAGENTA),
    "replace": ("R", RED),
    "r": ("R", RED),
    "command": ("C", YELLOW),
    "c": ("C", YELLOW),
}


def _format_vim_mode(vim_mode: str | None) -> str:
    key = vim_mode.strip().lower() if vim_mode is not None else ""
    if not key:
        return f"{RED}[!vim]{RESET}"
    char, color = _VIM_MODES.get(key, (key[0].upper(), DIM))
    return f"{color}[{char}]{RESET}"


_STATE_BADGE_MODES: Final[dict[str, str]] = {
    "accept-edits": "mode_edits",
}

_EXECUTION_MODES: Final[dict[str, tuple[str, str, str]]] = {
    "auto": ("mode_auto", "auto", AMBER),
    "plan": ("mode_plan", "plan", BLUE),
}


def _state_badge_mode(mode: str | None) -> str:
    if mode is None:
        return ""
    icon_key = _STATE_BADGE_MODES.get(mode.strip().lower())
    return get_icon(icon_key) if icon_key is not None else ""


def _format_execution_mode(mode: str | None) -> str | None:
    if mode is None:
        return None
    key = mode.strip().lower()
    if not key or key in _STATE_BADGE_MODES:
        return None
    if spec := _EXECUTION_MODES.get(key):
        icon_key, label, color = spec
        icon = get_icon(icon_key)
        text = " ".join(part for part in (icon, label) if part)
        return f"{color}{text}{RESET}"
    return f"{DIM}{mode}{RESET}"


def _format_directory(cwd: str, *, max_width: int | None = None) -> str:
    link = f"\033]8;;file://{cwd}\033\\{shorten_path(cwd, max_width=max_width)}\033]8;;\033\\"
    return f"{SKY_BLUE}{link}{RESET}"


def _format_quota_label(name: str, *, disambiguate: bool = False) -> str | None:
    low = name.lower()
    if low.startswith(("3p-", "3p_", "3p:")):
        return None
    remaining = name
    matched_prefix = ""
    for prefix in ("gemini-", "codex-"):
        if remaining.lower().startswith(prefix):
            matched_prefix = prefix
            remaining = remaining[len(prefix) :]
            break
    rem_low = remaining.lower()
    if rem_low == "5h":
        return f"{matched_prefix}{remaining}" if disambiguate and matched_prefix else remaining
    if rem_low in {"weekly", "7d"}:
        base = "7d"
        return f"{matched_prefix}{base}" if disambiguate and matched_prefix else base
    if rem_low.endswith(("-weekly", "-7d")):
        stem = remaining[: -len("-weekly")] if rem_low.endswith("-weekly") else remaining[: -len("-7d")]
        return f"{stem}-7d"
    if not rem_low.endswith("-5h") and "-" in remaining:
        return remaining.split("-", 1)[1]
    return remaining


def _quota_interval(name: str) -> str | None:
    low = name.lower()
    if low == "5h" or low.endswith(("-5h", "_5h", ":5h")):
        return "5h"
    if low in {"weekly", "7d"} or low.endswith(("-weekly", "-7d", "_weekly", "_7d")):
        return "7d"
    return None


def format_reset_duration(reset_in: TimeDelta | None) -> str | None:
    if reset_in is None or reset_in.total("seconds") <= 0:
        return None
    total_seconds = int(reset_in.total("seconds"))
    days = total_seconds // 86400
    remainder = total_seconds % 86400
    hours = remainder // 3600
    minutes = (remainder % 3600) // 60
    if days > 0:
        duration = f"{days}d{hours}h" if hours > 0 else f"{days}d"
    elif hours > 0:
        duration = f"{hours}h{minutes}m" if minutes > 0 else f"{hours}h"
    else:
        duration = f"{max(1, minutes)}m"
    formatted = f"↻ {duration}"
    if total_seconds <= 1800:
        return f"{CYAN}{formatted}{RESET}"
    return f"{DIM}{formatted}{RESET}"


def _format_quota_pair(name: str, quota: Quota, *, is_ambiguous: bool) -> tuple[str, str]:
    label = _format_quota_label(name, disambiguate=is_ambiguous) or name
    icon_text = f"{fullness_icon(quota.remaining)} " if use_icons() else ""
    value = f"{meter_color(quota.remaining)}{icon_text}{_format_meter(quota.remaining)}{RESET}"
    reset = format_reset_duration(quota.reset_in)
    return f"{DIM}{label}{RESET}", f"{value} {reset}" if reset is not None else value


def _ordered_quota_pairs(payload: AgyPayload) -> list[tuple[str, str]]:
    five_hour: list[tuple[str, str, str | None]] = []
    other: list[tuple[str, str, str | None]] = []
    for name in payload.quotas:
        base_label = _format_quota_label(name)
        if base_label is None:
            continue
        interval = _quota_interval(name)
        entry = (name, base_label, interval)
        if interval == "5h":
            five_hour.append(entry)
        else:
            other.append(entry)

    ordered = five_hour + other
    interval_counts: dict[str, int] = {}
    for _, _, interval in ordered:
        if interval is not None:
            interval_counts[interval] = interval_counts.get(interval, 0) + 1

    pairs: list[tuple[str, str]] = []
    for name, base_label, interval in ordered:
        quota = payload.quotas[name]
        is_ambiguous = bool(interval and interval_counts.get(interval, 0) > 1 and base_label == interval)
        pairs.append(_format_quota_pair(name, quota, is_ambiguous=is_ambiguous))
    return pairs


def _row_width(cells: Sequence[str], *, gap: int = _GAP_WIDTH) -> int:
    return sum(display_width(cell) for cell in cells) + gap * max(0, len(cells) - 1)


def _fit_row(cells: Sequence[str], max_width: int, *, gap: int = _GAP_WIDTH) -> list[str]:
    fitted = list(cells)
    while len(fitted) > 1 and _row_width(fitted, gap=gap) > max_width:
        fitted.pop()
    return fitted


def _identity_grid(rows: Sequence[tuple[str, str, str]]) -> Table:
    """One grid for all identity rows, so that every row starts in the same column after its icon."""
    with_icons = use_icons()
    grid = Table.grid(padding=(0, _ICON_GAP))
    columns = (1 if with_icons else 0) + 1 + (1 if any(row[2] for row in rows) else 0)
    for _ in range(columns):
        grid.add_column(justify="left", no_wrap=True, overflow="ellipsis")
    for row in rows:
        cells = (row if with_icons else row[1:])[:columns]
        grid.add_row(*(Text.from_ansi(cell, no_wrap=True, overflow="ellipsis") for cell in cells))
    return grid


def _stats_grid(rows: Sequence[Sequence[str]]) -> Table:
    grid = Table.grid(padding=(0, len(_ITEM_GAP)))
    column_count = max(len(row) for row in rows)
    for _ in range(column_count):
        grid.add_column(justify="left", no_wrap=True, overflow="ellipsis")
    for row in rows:
        cells = (*row, *("" for _ in range(column_count - len(row))))
        grid.add_row(*(Text.from_ansi(cell, no_wrap=True, overflow="ellipsis") for cell in cells))
    return grid


def _grid_width(rows: Sequence[Sequence[str]]) -> int:
    column_count = max(len(row) for row in rows)
    widths = [max(display_width(row[i]) for row in rows if i < len(row)) for i in range(column_count)]
    return sum(widths) + len(_ITEM_GAP) * (column_count - 1)


_PLAN_STRIPE_COLORS: Final[tuple[str, ...]] = (SKY_BLUE, RED, YELLOW, GREEN)


def _format_striped_text(text: str, colors: Sequence[str] = _PLAN_STRIPE_COLORS) -> str:
    parts: list[str] = []
    color_index = 0
    for char in text:
        if char.isspace():
            parts.append(char)
        else:
            parts.append(f"{BOLD}{colors[color_index % len(colors)]}{char}")
            color_index += 1
    return f"{''.join(parts)}{RESET}"


def _plan_band(payload: AgyPayload) -> Text | None:
    if not payload.is_new_session or payload.plan_tier is None or not payload.plan_tier:
        return None
    star = "★"
    banner = f"{YELLOW}{star}{RESET} {_format_striped_text(payload.plan_tier)} {YELLOW}{star}{RESET}"
    return Text.from_ansi(banner, no_wrap=True, overflow="ellipsis")


def _harness_row(payload: AgyPayload, max_width: int) -> tuple[str, str]:
    mode_badge = _state_badge_mode(payload.execution_mode)
    state_parts = " ".join(part for part in (payload.state, mode_badge) if part)
    color = _STATE_COLORS.get(payload.state, "\033[37m")
    lead = f"{color}[{state_parts}]{RESET} {_format_vim_mode(payload.vim_mode)}"

    model = _model_name(payload.model, payload.effort)
    cells = [lead, *([f"{BOLD}{model}{RESET}"] if model is not None else [])]
    return state_icon(payload.state), _ITEM_GAP.join(_fit_row(cells, max_width, gap=len(_ITEM_GAP)))


def _directory_row(payload: AgyPayload, max_width: int) -> tuple[str, str] | None:
    if payload.cwd is None:
        return None
    return get_icon("dir"), _format_directory(payload.cwd, max_width=max_width)


def _vcs_row(payload: AgyPayload, vcs: VcsState | None) -> tuple[str, str] | None:
    effective_vcs = vcs or payload.vcs
    if effective_vcs is None or (text := git_branch(effective_vcs)) is None:
        return None
    return get_icon("branch" if normalized_text(effective_vcs.branch) is not None else "detached"), text


def _settings(payload: AgyPayload) -> list[str]:
    """Values for the top right, in priority order."""
    mode = _format_execution_mode(payload.execution_mode)
    sandbox = payload.sandbox
    net_mode = None
    if sandbox is not None and sandbox.enabled:
        net_mode = "net" if sandbox.allow_network else "no-net"
    return [
        f"{DIM}{label}{RESET}  {value}" if label else value
        for label, value in (
            (label_icon("effort"), payload.effort),
            ("", mode),
            (label_icon("sandbox"), net_mode),
        )
        if value is not None
    ]


def _identity_rows(
    rows: Sequence[tuple[str, str]], settings: Sequence[str], max_width: int
) -> list[tuple[str, str, str]]:
    """Puts one setting to the right of each row. A setting that does not fit is omitted."""
    left_width = max(display_width(body) for _, body in rows)
    fitting = [item for item in settings if left_width + _ICON_GAP + display_width(item) <= max_width]
    return [(icon, body, fitting[index] if index < len(fitting) else "") for index, (icon, body) in enumerate(rows)]


def _stat_rows(payload: AgyPayload, max_width: int) -> list[list[str]]:
    """Shows subscription quotas. Cost is the fallback for sessions that have no quotas."""
    quotas = _ordered_quota_pairs(payload)
    if not quotas and payload.cost is not None:
        quotas = [(f"{DIM}{label_icon('spend')}{RESET}", _format_cost(payload.cost))]

    context: list[tuple[str, str]] = []
    if payload.remaining_context is not None:
        color = meter_color(payload.remaining_context)
        icon_text = f"{fullness_icon(payload.remaining_context)} " if use_icons() else ""
        value = f"{color}{icon_text}{_format_meter(payload.remaining_context)} left{RESET}"
        context = [(f"{DIM}{label_icon('context')}{RESET}", value)]

    activity = [
        (f"{DIM}{label_icon(label)}{RESET}", value)
        for label, value in (
            ("status", f"{BOLD}{RED}confirm{RESET}" if payload.confirmation_pending else None),
            ("tasks", f"{CYAN}{payload.task_count}{RESET}" if payload.task_count is not None else None),
            (
                "input",
                f"{YELLOW}{payload.pending_input_count}{RESET}" if payload.pending_input_count is not None else None,
            ),
        )
        if value is not None
    ]

    groups = [group for group in (quotas, context, activity) if group]
    paired = [[cell for pair in group[i : i + 2] for cell in pair] for group in groups for i in range(0, len(group), 2)]
    if not paired or _grid_width(paired) <= max_width:
        return paired
    return [list(pair) for group in groups for pair in group]


def render_statusline(payload: AgyPayload, vcs: VcsState | None) -> str:
    effective_width = max(1, payload.terminal_width)
    bordered = effective_width >= _MIN_BORDERED_WIDTH
    content_width = effective_width - (_BORDER_WIDTH if bordered else 0)
    body_width = max(1, content_width - (1 + _ICON_GAP if use_icons() else 0))
    identity = [
        row
        for row in (
            _harness_row(payload, body_width),
            _directory_row(payload, body_width),
            _vcs_row(payload, vcs),
        )
        if row is not None
    ]
    stats = _stat_rows(payload, content_width)
    banner = _plan_band(payload)
    bands: list[RenderableType] = [
        *([banner] if banner is not None else []),
        _identity_grid(_identity_rows(identity, _settings(payload), body_width)),
        *([Text(""), _stats_grid(stats)] if stats else []),
    ]

    console = Console(
        width=effective_width,
        force_terminal=True,
        color_system="truecolor",
        highlight=False,
        legacy_windows=False,
        _environ={},
    )
    with console.capture() as capture:
        group = Group(*bands)
        console.print(Panel(group, border_style="dim", padding=(0, 2), expand=False) if bordered else group)

    return "\n".join(line.rstrip() for line in capture.get().splitlines() if line.strip())
