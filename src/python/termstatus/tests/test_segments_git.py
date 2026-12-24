from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest

from termstatus.git_status import VcsState
from termstatus.git_view import tree_url, web_url
from termstatus.segments.constants import (
    CYAN,
    GREEN,
    YELLOW,
    get_icon,
)
from termstatus.segments.git import format_git_full, generate_git_segment


def _git_info(**overrides: Any) -> VcsState:
    defaults: dict[str, Any] = {
        "branch": "main",
        "origin_url": "https://github.com/example/repo",
        "dirty": False,
        "is_repo": True,
    }
    return VcsState(**{**defaults, **overrides})


class TestFormatGitFull:
    def test_branch_name_shown(self) -> None:
        res = format_git_full(_git_info())
        assert res is not None
        assert "main" in " ".join([r.segment.text for r in res])

    @pytest.mark.parametrize(
        ("overrides", "expected_tokens"),
        [
            ({}, [get_icon("clean")]),
            ({"dirty": True}, [YELLOW, get_icon("dirty")]),
            ({"staged": True}, [GREEN, get_icon("staged")]),
            ({"untracked": True}, [CYAN, get_icon("untracked")]),
        ],
    )
    def test_status_indicator(self, overrides: dict[str, Any], expected_tokens: list[str]) -> None:
        res = format_git_full(_git_info(**overrides))
        assert res is not None
        text = " ".join([r.segment.text for r in res])
        for token in expected_tokens:
            assert token in text

    def test_ahead_behind_shown(self) -> None:
        res = format_git_full(_git_info(ahead=3, behind=1))
        assert res is not None
        assert "↑3" in " ".join([r.segment.text for r in res])
        assert "↓1" in " ".join([r.segment.text for r in res])

    @pytest.mark.parametrize(
        ("stash_count", "expected_present", "expected_absent"),
        [
            (2, ["2", get_icon("stash")], []),
            (0, [], [get_icon("stash")]),
        ],
    )
    def test_stash_display(self, stash_count: int, expected_present: list[str], expected_absent: list[str]) -> None:
        res = format_git_full(_git_info(stash_count=stash_count))
        assert res is not None
        text = " ".join([r.segment.text for r in res])
        for token in expected_present:
            assert token in text
        for token in expected_absent:
            assert token not in text

    def test_remote_link_points_to_branch(self) -> None:
        res = format_git_full(_git_info(branch="feat/my-feature"))
        assert res is not None
        expected = "https://github.com/example/repo/tree/feat/my-feature"
        assert expected in " ".join([r.segment.text for r in res])

    def test_gitlab_remote_link_uses_dash_tree(self) -> None:
        res = format_git_full(
            _git_info(
                origin_url="https://gitlab.com/org/project",
                branch="main",
            )
        )
        assert res is not None
        assert "https://gitlab.com/org/project/-/tree/main" in " ".join([r.segment.text for r in res])

    def test_no_remote_no_link(self) -> None:
        res = format_git_full(_git_info(origin_url=None))
        assert res is not None
        assert get_icon("remote") not in " ".join([r.segment.text for r in res])

    def test_worktree_uses_worktree_icon(self) -> None:
        res = format_git_full(_git_info(), is_worktree=True)
        assert res is not None
        assert get_icon("worktree") in " ".join([r.segment.text for r in res])
        assert get_icon("branch") not in " ".join([r.segment.text for r in res])

    def test_chips_go_on_the_row_below_the_branch(self) -> None:
        res = format_git_full(_git_info())
        assert res is not None
        assert [r.line for r in res] == [3, 3, 4, 4]

    def test_returns_none_for_none_input(self) -> None:
        assert format_git_full(None) == []


class TestGenerateGitSegment:
    @pytest.mark.asyncio
    async def test_generates_segment_from_probe(self) -> None:
        vcs = VcsState(
            "feature-branch",
            True,
            True,
            ahead=1,
            origin_url="git@github.com:user/repo.git",
            untracked=True,
            stash_count=2,
        )
        with patch("termstatus.segments.git.probe_git", new=AsyncMock(return_value=vcs)):
            results = await generate_git_segment(Path("/tmp/repo"), False)

        text = " ".join(r.segment.text for r in results)
        assert "feature-branch" in text
        assert "https://github.com/user/repo/tree/feature-branch" in text
        assert YELLOW in text and CYAN in text
        assert "↑1" in text and get_icon("stash") in text

    @pytest.mark.asyncio
    async def test_detached_head_shows_the_commit(self) -> None:
        vcs = VcsState(None, False, True, commit="0123456789abcdef")
        with patch("termstatus.segments.git.probe_git", new=AsyncMock(return_value=vcs)):
            results = await generate_git_segment(Path("/tmp/repo"), False)

        assert "detached@0123456" in " ".join(r.segment.text for r in results)


@pytest.mark.parametrize(
    "origin",
    [
        "git@github.com:user/repo.git",
        "ssh://git@github.com/user/repo",
        "https://name@github.com/user/repo.git",
    ],
)
def test_web_url_normalizes_remotes(origin: str) -> None:
    assert web_url(origin) == "https://github.com/user/repo"


def test_tree_url_uses_the_gitlab_form() -> None:
    assert tree_url("https://gitlab.com/group/repo", "main") == "https://gitlab.com/group/repo/-/tree/main"
