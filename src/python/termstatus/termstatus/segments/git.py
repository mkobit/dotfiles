from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from whenever import TimeDelta

from termstatus.git_status import probe_git
from termstatus.layout import Segment, SegmentGenerationResult
from termstatus.segments.constants import (
    CYAN,
    DIM,
    GREEN,
    LAVENDER,
    RED,
    RESET,
    YELLOW,
    get_icon,
)

# Wider than agy's probe budget: slow git wrappers can exceed 100 ms per call.
# The first repository row. Each repository uses this row and the one below it.
BRANCH_LINE: Final = 3

_GIT_TIMEOUT: Final[TimeDelta] = TimeDelta(milliseconds=300)


@dataclass
class GitInfo:
    branch: str
    remote: str | None = None
    dirty: bool = False
    staged: bool = False
    untracked: bool = False
    ahead: int = 0
    behind: int = 0
    is_repo: bool = True
    is_worktree: bool = False
    stash_count: int = 0


def _normalize_remote(url: str | None) -> str | None:
    if url is None:
        return None
    if url.startswith("git@"):
        url = url.replace(":", "/").replace("git@", "https://")
    return url.removesuffix(".git")


def build_branch_url(remote: str, branch: str) -> str:
    if branch == "HEAD":
        return remote
    if "gitlab.com" in remote:
        return f"{remote}/-/tree/{branch}"
    return f"{remote}/tree/{branch}"


async def fetch_git_info(cwd: Path, is_worktree: bool) -> GitInfo | None:
    vcs = await probe_git(str(cwd), _GIT_TIMEOUT)
    if vcs is None:
        return None
    return GitInfo(
        branch=vcs.branch or "HEAD",
        remote=_normalize_remote(vcs.origin_url),
        dirty=vcs.dirty,
        staged=vcs.staged,
        untracked=vcs.untracked,
        ahead=vcs.ahead,
        behind=vcs.behind,
        is_repo=vcs.is_repo,
        is_worktree=is_worktree,
        stash_count=vcs.stash_count,
    )


async def generate_git_segment(cwd: Path, is_worktree: bool) -> Sequence[SegmentGenerationResult]:
    return format_git_full(await fetch_git_info(cwd, is_worktree))


def format_status_badge(info: GitInfo) -> str:
    status_parts = [
        f"{YELLOW}{get_icon('dirty')} modified{RESET}" if info.dirty else None,
        f"{GREEN}{get_icon('staged')} staged{RESET}" if info.staged else None,
        f"{CYAN}{get_icon('untracked')} untracked{RESET}" if info.untracked else None,
    ]
    filled = [s for s in status_parts if s is not None]
    if not filled:
        filled = [f"{GREEN}{get_icon('clean')} clean{RESET}"]
    return "  ".join(filled)


def format_right_parts(info: GitInfo) -> list[str]:
    right_parts = [
        f"{GREEN}↑{info.ahead} ahead{RESET}" if info.ahead > 0 else None,
        f"{RED}↓{info.behind} behind{RESET}" if info.behind > 0 else None,
        f"{YELLOW}{get_icon('stash')} {info.stash_count} stashed{RESET}" if info.stash_count > 0 else None,
    ]
    return [p for p in right_parts if p is not None]


def format_source_icon(remote: str | None) -> str:
    """The lead icon of the status row. It names the host and links to the repository."""
    if remote is None or not remote:
        return get_icon("git")
    host = "github" if "github.com" in remote else "gitlab" if "gitlab.com" in remote else "remote"
    return f"\033]8;;{remote}\033\\{get_icon(host) or get_icon('remote')}\033]8;;\033\\"


def format_git_full(info: GitInfo | None) -> list[SegmentGenerationResult]:
    if not info:
        return []
    return list(format_repo("", info, line=BRANCH_LINE, generator="internal.git"))


_MAX_BRANCH_LEN = 32


def _truncate(text: str, max_len: int) -> str:
    if len(text) <= max_len:
        return text
    return text[: max_len - 1] + "…"


def format_repo(
    label: str,
    info: GitInfo,
    line: int,
    label_width: int = 0,
    generator: str = "internal.chezmoi",
) -> Sequence[SegmentGenerationResult]:
    # label/body/right map to render.py's shared lead/body/right table columns —
    # cross-row alignment is that table's job now, not this function's. It aligns
    # column boundaries across rows, but the label and branch share one cell here,
    # so a ragged label (e.g. "overlay" vs "base") would still offset the branch
    # text within that cell; label_width pads the label so branches line up too.
    branch_url = build_branch_url(info.remote, info.branch) if bool(info.remote) else None
    branch_label = _truncate(info.branch, _MAX_BRANCH_LEN)
    branch_display = f"\033]8;;{branch_url}\033\\{branch_label}\033]8;;\033\\" if bool(branch_url) else branch_label

    label_prefix = f"{DIM}{label.ljust(label_width)}{RESET}  " if label else ""
    body_text = f"{label_prefix}{LAVENDER}{branch_display}{RESET}"
    badge_text = format_status_badge(info)

    right_filled = format_right_parts(info)

    results = [
        SegmentGenerationResult(
            line=line,
            index=0,
            column=0,
            segment=Segment(text=get_icon("worktree" if info.is_worktree else "branch")),
            generator=generator,
            cache_duration=TimeDelta(seconds=5),
        ),
        SegmentGenerationResult(
            line=line,
            index=0,
            column=1,
            segment=Segment(text=body_text),
            generator=generator,
            cache_duration=TimeDelta(seconds=5),
        ),
        SegmentGenerationResult(
            line=line + 1,
            index=0,
            column=0,
            segment=Segment(text=format_source_icon(info.remote)),
            generator=generator,
            cache_duration=TimeDelta(seconds=5),
        ),
        SegmentGenerationResult(
            line=line + 1,
            index=0,
            column=1,
            segment=Segment(text=badge_text),
            generator=generator,
            cache_duration=TimeDelta(seconds=5),
        ),
    ]

    if right_filled:
        results = [
            *results,
            SegmentGenerationResult(
                line=line + 1,
                index=10,
                column=1,
                segment=Segment(text=" ".join(right_filled)),
                generator=generator,
                cache_duration=TimeDelta(seconds=5),
            ),
        ]

    return results
