"""Renders a VcsState. Each harness fills in the state, and this module draws it."""

import re
from typing import Final

from termstatus.git_status import VcsState
from termstatus.segments.constants import CYAN, DIM, GREEN, LAVENDER, RED, RESET, YELLOW, get_icon
from termstatus.terminal_text import normalized_text

_MAX_BRANCH_LEN: Final = 32
_SSH_REMOTE: Final = re.compile(r"(?:ssh://)?git@([^/:\s]+)[:/](\S+)")
_WEB_REMOTE: Final = re.compile(r"(?:https?|git)://(?:[^/@\s]+@)?([^/\s]+)/(\S+)")


def web_url(origin: str | None) -> str | None:
    """The web address of a remote. It drops any user name or token."""
    if origin is None:
        return None
    text = origin.strip()
    match = _SSH_REMOTE.fullmatch(text) or _WEB_REMOTE.fullmatch(text)
    if match is None:
        return None
    path = match.group(2).rstrip("/").removesuffix(".git")
    return f"https://{match.group(1)}/{path}"


def tree_url(url: str, branch: str) -> str:
    return f"{url}/-/tree/{branch}" if "gitlab.com" in url else f"{url}/tree/{branch}"


def _link(text: str, url: str | None) -> str:
    return f"\033]8;;{url}\033\\{text}\033]8;;\033\\" if url is not None else text


def _truncate(text: str) -> str:
    return text if len(text) <= _MAX_BRANCH_LEN else text[: _MAX_BRANCH_LEN - 1] + "…"


def branch_text(vcs: VcsState) -> str:
    """The branch, with its upstream when the names differ, or the detached commit."""
    url = web_url(vcs.origin_url)
    if (branch := normalized_text(vcs.branch)) is not None:
        local = _link(_truncate(branch), tree_url(url, branch) if url is not None else None)
        upstream = normalized_text(vcs.upstream)
        if upstream is None or upstream.partition("/")[2] == branch:
            return f"{LAVENDER}{local}{RESET}"
        remote = _link(_truncate(upstream), url)
        return f"{DIM}<{RESET}{LAVENDER}{local}{RESET} {DIM}→{RESET} {CYAN}{remote}{RESET}{DIM}>{RESET}"
    if (commit := normalized_text(vcs.commit)) is not None:
        linked = _link(commit[:7], f"{url}/commit/{commit}" if url is not None else None)
        return f"{YELLOW}(detached@{linked}){RESET}"
    return f"{YELLOW}(detached){RESET}"


def status_chips(vcs: VcsState) -> str:
    chips = [
        f"{YELLOW}REBASE{RESET}" if vcs.rebase else None,
        f"{YELLOW}{get_icon('dirty')} modified{RESET}" if vcs.dirty else None,
        f"{GREEN}{get_icon('staged')} staged{RESET}" if vcs.staged else None,
        f"{CYAN}{get_icon('untracked')} untracked{RESET}" if vcs.untracked else None,
        f"{CYAN}↑{vcs.ahead}{RESET}" if vcs.ahead else None,
        f"{RED}↓{vcs.behind}{RESET}" if vcs.behind else None,
        f"{YELLOW}{get_icon('stash')} {vcs.stash_count} stashed{RESET}" if vcs.stash_count else None,
    ]
    return "  ".join(chip for chip in chips if chip is not None) or f"{GREEN}{get_icon('clean')}{RESET}"


def branch_icon(vcs: VcsState, *, is_worktree: bool = False) -> str:
    if normalized_text(vcs.branch) is None:
        return get_icon("detached")
    return get_icon("worktree" if is_worktree else "branch")


def source_icon(origin: str | None) -> str:
    """The lead icon of the status row. It names the host and links to the repository."""
    url = web_url(origin)
    if url is None:
        return get_icon("git")
    host = "github" if "github.com" in url else "gitlab" if "gitlab.com" in url else "remote"
    return _link(get_icon(host) or get_icon("remote"), url)
