from collections.abc import Sequence
from pathlib import Path
from typing import Final

from whenever import TimeDelta

from termstatus.git_status import VcsState, probe_git
from termstatus.git_view import branch_icon, branch_text, source_icon, status_chips
from termstatus.layout import Segment, SegmentGenerationResult
from termstatus.segments.constants import DIM, RESET

# The first repository row. Each repository uses this row and the one below it.
BRANCH_LINE: Final = 3

# Wider than agy's probe budget: slow git wrappers can exceed 100 ms per call.
_GIT_TIMEOUT: Final[TimeDelta] = TimeDelta(milliseconds=300)


async def fetch_git_info(cwd: Path) -> VcsState | None:
    return await probe_git(str(cwd), _GIT_TIMEOUT)


async def generate_git_segment(cwd: Path, is_worktree: bool) -> Sequence[SegmentGenerationResult]:
    return format_git_full(await fetch_git_info(cwd), is_worktree)


def format_git_full(vcs: VcsState | None, is_worktree: bool = False) -> list[SegmentGenerationResult]:
    if vcs is None:
        return []
    return list(format_repo("", vcs, line=BRANCH_LINE, generator="internal.git", is_worktree=is_worktree))


def format_repo(
    label: str,
    vcs: VcsState,
    line: int,
    label_width: int = 0,
    generator: str = "internal.chezmoi",
    is_worktree: bool = False,
) -> Sequence[SegmentGenerationResult]:
    # The label and the branch share one cell, so pad the label to align the branches.
    label_prefix = f"{DIM}{label.ljust(label_width)}{RESET}  " if label else ""
    cells = (
        (line, 0, branch_icon(vcs, is_worktree=is_worktree)),
        (line, 1, f"{label_prefix}{branch_text(vcs)}"),
        (line + 1, 0, source_icon(vcs.origin_url)),
        (line + 1, 1, status_chips(vcs)),
    )
    return [
        SegmentGenerationResult(
            line=row,
            index=0,
            column=column,
            segment=Segment(text=text),
            generator=generator,
            cache_duration=TimeDelta(seconds=5),
        )
        for row, column, text in cells
    ]
