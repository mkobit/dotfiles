import asyncio
import os
import shutil
import sys
from collections.abc import Iterable, Sequence
from enum import Enum

from rich.console import Console, Group
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from termstatus.layout import SegmentGenerationResult
from termstatus.payload import StatusLineStdIn
from termstatus.segments.constants import BOLD, CLAUDE_ORANGE, PINK, RESET, SKY_BLUE, STAT_SEPARATOR


async def _run_cmd(cmd: list[str], *, timeout: float = 2.0) -> str | None:
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        if proc.returncode == 0 and stdout:
            return stdout.decode().strip()
    except TimeoutError, OSError:
        pass
    return None


async def _run_shell_cmd(cmd: str, *, timeout: float = 2.0) -> str | None:
    try:
        proc = await asyncio.create_subprocess_shell(
            cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        if proc.returncode == 0 and stdout:
            return stdout.decode().strip()
    except TimeoutError, OSError:
        pass
    return None


def _parse_positive_int(value: str) -> int | None:
    try:
        parsed = int(value)
        return parsed if parsed > 0 else None
    except ValueError:
        return None


async def probe_terminal_width(payload_width: int | None = None) -> int | None:
    if payload_width is not None and payload_width > 0:
        return payload_width

    override = os.environ.get("TERMSTATUS_WIDTH")
    if bool(override):
        parsed = _parse_positive_int(override)
        if parsed is not None:
            return parsed

    env_columns = os.environ.get("COLUMNS")
    if bool(env_columns):
        parsed = _parse_positive_int(env_columns)
        if parsed is not None:
            return parsed

    for stream in (sys.stdout, sys.stderr, sys.stdin):
        if stream and hasattr(stream, "isatty") and stream.isatty():
            try:
                size = os.get_terminal_size(stream.fileno())
                if size.columns > 0:
                    return size.columns
            except OSError, ValueError:
                pass

    size = shutil.get_terminal_size(fallback=(80, 24))
    return size.columns if size.columns > 0 else 80


# Border and padding on both sides.
_PANEL_WIDTH = 6
_MARGIN = 4


def _effective_width(probed: int | None) -> int:
    # The panel takes _PANEL_WIDTH. The margin keeps it clear of the padding that the caller adds.
    raw = (probed or 80) - _PANEL_WIDTH - _MARGIN
    return max(20, min(raw, 110))


def _group_segments_by_line(
    segments: Sequence[SegmentGenerationResult],
) -> dict[int, Sequence[SegmentGenerationResult]]:
    by_line: dict[int, list[SegmentGenerationResult]] = {}
    for seg in segments:
        by_line.setdefault(seg.line, []).append(seg)
    return {k: sorted(v, key=lambda s: s.index) for k, v in sorted(by_line.items())}


_LEAD_COLUMN = 0
_BODY_COLUMN = 1
_BADGE_COLUMN = 2
# Extra space that separates the trailing cell from the body.
_TRAILING_GUTTER = "   "
# Segments on this line and below go in the labeled stats grid.
STATS_LINE = 9
_STATS_COLUMNS = 4
_STATS_GAP = 2
_IDENTITY_GAP = 1
_METER_GAP = 6
# Label, icon, number and extra.
_PAIR_WIDTH = 4
_NUMBER_PART = 2


def _build_row_cells(line_segs: Sequence[SegmentGenerationResult]) -> tuple[Text, Text, Text]:
    lead = [s for s in line_segs if (s.column or 0) == _LEAD_COLUMN]
    body = [s for s in line_segs if (s.column or 0) == _BODY_COLUMN]
    trailing = [s for s in line_segs if (s.column or 0) >= _BADGE_COLUMN]
    lead_text = " ".join(s.segment.text for s in lead)
    body_text = "  ".join(s.segment.text for s in body)
    trailing_text = "  ".join(s.segment.text for s in trailing)
    # Everything from badge onward (bracket tags, trailing git icons, a token
    # ratio, ...) shares ONE cell rather than each getting its own aligned
    # column. A column that only one or two rows ever populate has nothing to
    # align against, so Rich pushes it out to an isolated, disconnected
    # position — confirmed twice now (trailing git icons, then the token
    # ratio). One shared "whatever comes after body" cell avoids that by
    # construction: it always sits immediately after ITS OWN row's body.
    return (
        Text.from_ansi(lead_text, no_wrap=True) if lead_text else Text(""),
        Text.from_ansi(body_text, no_wrap=True) if body_text else Text(""),
        Text.from_ansi(_TRAILING_GUTTER + trailing_text, no_wrap=True) if trailing_text else Text(""),
    )


def identity_grid(rows: Sequence[tuple[Text, Text, Text]], max_width: int) -> Table:
    """A narrow terminal puts each trailing cell below its body, so that neither is cut off."""
    widths = [max((row[column].cell_len for row in rows), default=0) for column in range(3)]
    if sum(widths) + _IDENTITY_GAP * 2 > max_width:
        rows = [
            folded
            for lead, body, trailing in rows
            for folded in (
                (lead, body, Text("")),
                *(
                    [(Text(""), trailing[len(trailing.plain) - len(trailing.plain.lstrip()) :], Text(""))]
                    if trailing.plain
                    else []
                ),
            )
        ]

    grid = Table.grid(padding=(0, _IDENTITY_GAP))
    grid.add_column(no_wrap=True)
    grid.add_column(no_wrap=True, max_width=max_width, overflow="ellipsis")
    grid.add_column(no_wrap=True)
    for row in rows:
        grid.add_row(*row)
    return grid


def _pair_cells(label: str, value: str) -> tuple[Text, Text, Text, Text]:
    """The label, icon, number and extra cells of one stat."""
    parts = value.split(STAT_SEPARATOR)
    icon, number, extra = parts if len(parts) == 3 else ("", value, "")
    return (
        Text.from_ansi(label, no_wrap=True),
        Text.from_ansi(icon, no_wrap=True),
        Text.from_ansi(number, no_wrap=True, overflow="ellipsis"),
        Text.from_ansi(extra, no_wrap=True),
    )


def _pairs_table(rows: Sequence[Sequence[tuple[str, str]]]) -> Table:
    """Rich sizes each part of each stat, and right-aligns the numbers.
    A part that no row uses gets no column, so that it takes no space.
    """
    pair_count = max((len(row) for row in rows), default=0)
    cells = [
        [cell for index in range(pair_count) for cell in _pair_cells(*(row[index] if index < len(row) else ("", "")))]
        for row in rows
    ]
    used = [column for column in range(pair_count * _PAIR_WIDTH) if any(row[column].plain for row in cells)]
    grid = Table.grid(padding=(0, _IDENTITY_GAP))
    for column in used:
        part = column % _PAIR_WIDTH
        if part == 0 and column:
            grid.add_column(min_width=_STATS_GAP - 1)
        grid.add_column(no_wrap=True, justify="right" if part == _NUMBER_PART else "left", overflow="ellipsis")
    for row in cells:
        grid.add_row(
            *(
                cell
                for column in used
                for cell in ((Text(""), row[column]) if column % _PAIR_WIDTH == 0 and column else (row[column],))
            )
        )
    return grid


def _pairs(row: dict[int, str]) -> list[tuple[str, str]]:
    return [(row[start], row.get(start + 1, "")) for start in range(0, _STATS_COLUMNS, 2) if bool(row.get(start))]


def _stats_grid(rows: Sequence[dict[int, str]], max_width: int) -> Table:
    """A separate grid, so that a long path does not push the stat columns apart.
    A narrow terminal gets one label and value pair on each row.
    """
    grid = _pairs_table([_pairs(row) for row in rows])
    console = Console(width=max_width)
    if console.measure(grid, options=console.options.update(max_width=1000)).maximum <= max_width:
        return grid
    return _pairs_table([[pair] for row in rows for pair in _pairs(row)])


def _beside(identity: Table, rows: Sequence[dict[int, str]], max_width: int) -> Table | None:
    """Puts one label and value pair on each row, to the right of the identity rows.
    Returns None when the terminal is too narrow for both.
    """
    pairs = [[pair] for row in rows for pair in _pairs(row)]
    if not pairs:
        return None
    meters = _pairs_table(pairs)

    console = Console(width=max_width)
    unbounded = console.options.update(max_width=1000)
    needed = sum(console.measure(table, options=unbounded).maximum for table in (identity, meters))
    if needed + _METER_GAP > max_width:
        return None

    outer = Table.grid(padding=(0, _METER_GAP))
    outer.add_column()
    outer.add_column()
    outer.add_row(identity, meters)
    return outer


class Harness(Enum):
    """The agent that shows the status line. Each mark is three rows of half blocks."""

    CLAUDE = ("claude", CLAUDE_ORANGE, ("▄ █ ▄", " ███ ", "▀ █ ▀"))
    AGY = ("agy", SKY_BLUE, (" ▄█▄ ", "▄█ █▄", "█   █"))

    def __init__(self, label: str, color: str, rows: tuple[str, str, str]) -> None:
        self.label = label
        self.color = color
        self.rows = rows


_MARK_WIDTH = 5
_MARK_GAP = 2
# Below this width the mark would take too much of the panel, so the border names the harness.
_MARK_MIN_WIDTH = 60


def mark_width(max_width: int) -> int:
    """The cells that the large mark takes from a panel of this width."""
    return _MARK_WIDTH + _MARK_GAP if max_width >= _MARK_MIN_WIDTH else 0


def compose(
    identity: Table, stat_rows: Sequence[dict[int, str]], max_width: int, harness: Harness
) -> list[Table | Text]:
    """Puts the harness mark at the top left of the content."""
    taken = mark_width(max_width)
    if not taken:
        return _compose_content(identity, stat_rows, max_width)
    mark = Text.from_ansi("\n".join(f"{harness.color}{row}{RESET}" for row in harness.rows), no_wrap=True)
    outer = Table.grid(padding=(0, _MARK_GAP))
    outer.add_column(width=_MARK_WIDTH, no_wrap=True)
    outer.add_column()
    outer.add_row(mark, Group(*_compose_content(identity, stat_rows, max_width - taken)))
    return [outer]


def harness_title(harness: Harness, max_width: int, session: str | None = None) -> Text | None:
    """The top left of the border. It names the harness when the panel has no mark."""
    parts = [
        None if mark_width(max_width) else f"{harness.color}{harness.label}{RESET}",
        f"{BOLD}{PINK}#{session}{RESET}" if session else None,
    ]
    text = " ".join(part for part in parts if part is not None)
    if not text:
        return None
    title = Text.from_ansi(text, no_wrap=True)
    title.overflow = "ellipsis"
    # The title must not take the dim style of the border.
    title.stylize("not dim")
    return title


def _compose_content(identity: Table, stat_rows: Sequence[dict[int, str]], max_width: int) -> list[Table | Text]:
    """Puts the stats beside the identity rows, or below them when the terminal is too narrow."""
    beside = _beside(identity, stat_rows, max_width) if identity.row_count else None
    if beside is not None:
        return [beside]
    stats = _stats_grid(stat_rows, max_width)
    if not stats.row_count:
        return [identity]
    return [identity, Text(""), stats] if identity.row_count else [stats]


def render_lines(
    payload: StatusLineStdIn | None,
    segments: Iterable[SegmentGenerationResult],
    *,
    terminal_width: int | None = None,
) -> list[str]:
    """Renders segments as one shared table: lead/body columns size to the
    widest content across every row, so every row's cells start at the same
    position. Everything trailing (badges, status icons, secondary values)
    shares one cell per row instead of each being its own aligned column, so
    it always sits right next to that row's own content.
    """
    segments_list = list(segments)
    if not segments_list:
        return []

    effective_width = _effective_width(terminal_width)
    lines_map = _group_segments_by_line(segments_list)

    identity = identity_grid(
        [_build_row_cells(segs) for line, segs in lines_map.items() if line < STATS_LINE], effective_width
    )

    stat_rows = [
        {s.column or 0: s.segment.text for s in segs} for line, segs in lines_map.items() if line >= STATS_LINE
    ]
    tables = compose(identity, stat_rows, effective_width, Harness.CLAUDE)

    console = Console(
        width=effective_width + _PANEL_WIDTH,
        force_terminal=True,
        color_system="truecolor",
        highlight=False,
    )

    session = payload.session_name if payload is not None else None
    title = harness_title(Harness.CLAUDE, effective_width, session)
    renderable = Group(*tables)

    with console.capture() as capture:
        console.print(
            Panel(renderable, title=title, title_align="left", border_style="dim", padding=(0, 2), expand=False)
        )

    return [line.rstrip() for line in capture.get().splitlines() if line.strip()]
