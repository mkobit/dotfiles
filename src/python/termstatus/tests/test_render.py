import pytest
from rich.console import Console
from rich.text import Text

from termstatus.layout import Segment, SegmentGenerationResult
from termstatus.payload import StatusLineStdIn
from termstatus.render import STATS_LINE, Harness, compose, harness_title, identity_grid, render_lines


def test_render_lines_groups_by_line_and_aligns_columns():
    payload = StatusLineStdIn()

    segments = [
        SegmentGenerationResult(line=0, index=0, segment=Segment(text="A0")),
        SegmentGenerationResult(line=0, index=10, segment=Segment(text="A10")),
        SegmentGenerationResult(line=1, index=0, segment=Segment(text="B0")),
        # Missing index 10 in line 1
        SegmentGenerationResult(line=2, index=0, segment=Segment(text="C0")),
        SegmentGenerationResult(line=2, index=10, segment=Segment(text="C10")),
    ]

    lines = render_lines(payload, segments)

    # Output with Rich Panel should have borders (top and bottom) + 3 rows = 5 lines.
    assert len(lines) == 5

    assert "A0" in lines[1] and "A10" in lines[1]
    assert "B0" in lines[2]
    assert "B10" not in lines[2]
    assert "C0" in lines[3] and "C10" in lines[3]


def test_render_lines_narrow_terminal():
    payload = StatusLineStdIn()

    segments = [
        SegmentGenerationResult(
            line=0, index=0, segment=Segment(text="Long text that would usually wrap or exceed narrow width")
        ),
        SegmentGenerationResult(line=0, index=10, segment=Segment(text="More text")),
    ]

    lines = render_lines(payload, segments, terminal_width=40)

    # Output with Rich Panel should have borders (top and bottom) + content = at least 3 lines.
    assert len(lines) >= 3
    assert any(line.strip() for line in lines)


@pytest.mark.parametrize(("width", "rows"), [(120, 1), (30, 2)])
def test_stat_pairs_fold_on_a_narrow_terminal(width: int, rows: int) -> None:
    segments = [
        SegmentGenerationResult(
            line=STATS_LINE, index=column, column=column, generator="test", segment=Segment(text=text)
        )
        for column, text in enumerate(("context", "25% left of the window", "compacts", "~400k"))
    ]
    lines = render_lines(None, segments, terminal_width=width)
    assert len(lines) == max(rows, len(Harness.CLAUDE.rows) if width >= 60 else 0) + 2
    assert any("~400k" in line for line in lines)


@pytest.mark.parametrize(("width", "beside"), [(120, True), (50, False)])
def test_meters_go_beside_identity_rows_when_they_fit(width: int, beside: bool) -> None:
    segments = [
        SegmentGenerationResult(line=0, index=0, column=1, generator="test", segment=Segment(text="model " * 5)),
        SegmentGenerationResult(line=STATS_LINE, index=0, column=0, generator="test", segment=Segment(text="5h")),
        SegmentGenerationResult(
            line=STATS_LINE, index=1, column=1, generator="test", segment=Segment(text="63% left now")
        ),
    ]
    lines = render_lines(None, segments, terminal_width=width)
    assert any("model" in line and "63%" in line for line in lines) is beside
    assert any("63% left now" in line for line in lines)


@pytest.mark.parametrize("harness", list(Harness))
def test_each_harness_shows_its_mark_or_its_name(harness: Harness) -> None:
    identity = identity_grid([(Text(""), Text("model"), Text(""))], 80)

    def draw(width: int) -> str:
        console = Console(width=width)
        with console.capture() as capture:
            console.print(*compose(identity, [], width, harness))
        return capture.get()

    assert all(row.rstrip() in draw(80) for row in harness.rows)
    assert harness_title(harness, 80) is None
    assert harness.label in harness_title(harness, 40).plain
