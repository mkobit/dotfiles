import asyncio
import os
import shutil
import sys
from collections.abc import Iterable, Sequence

from rich.console import Console, Group
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from termstatus.layout import SegmentGenerationResult
from termstatus.payload import StatusLineStdIn
from termstatus.segments.constants import CYAN, RESET
from termstatus.segments.git import GitInfo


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


def _effective_width(probed: int | None) -> int:
    # Panel border + padding takes 6 chars (│ + two spaces each side + │)
    raw = (probed or 80) - 6
    return max(20, min(raw, 90))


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
_STATS_GAP = 3
_IDENTITY_GAP = 2


def _build_row_cells(line_segs: Sequence[SegmentGenerationResult]) -> tuple[Text, Text, Text]:
    lead = [s for s in line_segs if (s.column or 0) == _LEAD_COLUMN]
    body = [s for s in line_segs if (s.column or 0) == _BODY_COLUMN]
    trailing = [s for s in line_segs if (s.column or 0) >= _BADGE_COLUMN]
    lead_text = " ".join(s.segment.text for s in lead)
    body_text = "   ".join(s.segment.text for s in body)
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


def _identity_grid(rows: Sequence[tuple[Text, Text, Text]], max_width: int) -> Table:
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


def _stats_grid(rows: Sequence[dict[int, str]], max_width: int) -> Table:
    """A separate grid, so that a long path does not push the stat columns apart.
    A narrow terminal gets one label and value pair on each row.
    """
    cells = [[Text.from_ansi(row.get(column, ""), no_wrap=True) for column in range(_STATS_COLUMNS)] for row in rows]
    widths = [max((row[column].cell_len for row in cells), default=0) for column in range(_STATS_COLUMNS)]
    column_count = _STATS_COLUMNS
    if sum(widths) + _STATS_GAP * (_STATS_COLUMNS - 1) > max_width:
        column_count = 2
        cells = [row[start : start + 2] for row in cells for start in (0, 2) if row[start].plain]

    grid = Table.grid(padding=(0, _STATS_GAP))
    for _ in range(column_count):
        grid.add_column(no_wrap=True, overflow="ellipsis")
    for row in cells:
        grid.add_row(*row)
    return grid


def render_lines(
    payload: StatusLineStdIn | None,
    git_info: GitInfo | None,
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

    identity = _identity_grid(
        [_build_row_cells(segs) for line, segs in lines_map.items() if line < STATS_LINE], effective_width
    )

    stats = _stats_grid(
        [{s.column or 0: s.segment.text for s in segs} for line, segs in lines_map.items() if line >= STATS_LINE],
        effective_width,
    )

    tables: list[Table | Text] = [identity]
    if stats.row_count:
        tables = [*tables, Text(""), stats] if identity.row_count else [stats]

    console = Console(
        width=effective_width,
        force_terminal=True,
        color_system="truecolor",
        highlight=False,
    )

    if payload is not None and bool(payload.session_name):
        session_text = Text.from_ansi(f"{CYAN}#{payload.session_name}{RESET}", no_wrap=True)
        session_text.overflow = "ellipsis"
        tables = [session_text, *tables]
    renderable = Group(*tables)

    with console.capture() as capture:
        console.print(Panel(renderable, border_style="dim", padding=(0, 2), expand=False))

    return [line.rstrip() for line in capture.get().splitlines() if line.strip()]
