import asyncio
from collections.abc import Sequence
from pathlib import Path

from termstatus.layout import SegmentGenerationResult
from termstatus.segments.git import BRANCH_LINE, fetch_git_info
from termstatus.segments.git import format_repo as _format_repo

_BASE_RELATIVE_PATH = Path("src/base")


def detect_chezmoi_root(cwd: Path) -> Path | None:
    current = cwd.resolve()
    while current != current.parent:
        if (current / ".chezmoiroot").exists():
            return current
        current = current.parent
    return None


async def generate_chezmoi_segment(cwd: Path, chezmoi_root: Path) -> Sequence[SegmentGenerationResult]:
    base_path = chezmoi_root / _BASE_RELATIVE_PATH
    has_base = (base_path / ".git").exists()

    if has_base:
        overlay_info, base_info = await asyncio.gather(
            fetch_git_info(chezmoi_root, False),
            fetch_git_info(base_path, False),
        )
        if overlay_info is None and base_info is None:
            return []
        label_width = max(len("overlay"), len("base"))
        return [
            *(_format_repo("overlay", overlay_info, line=BRANCH_LINE, label_width=label_width) if overlay_info else []),
            *(_format_repo("base", base_info, line=BRANCH_LINE + 2, label_width=label_width) if base_info else []),
        ]

    repo_info = await fetch_git_info(chezmoi_root, False)
    if repo_info is None:
        return []
    return [*_format_repo("", repo_info, line=BRANCH_LINE)]
