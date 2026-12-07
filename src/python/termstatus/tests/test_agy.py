import io
import json
import re
import sys
from collections.abc import Mapping, MutableMapping
from dataclasses import FrozenInstanceError
from pathlib import Path
from typing import cast
from unittest.mock import AsyncMock, patch

import pytest
from whenever import TimeDelta

from termstatus.agy.cli import render_from_stdin
from termstatus.agy.git import fallback_vcs, resolve_vcs
from termstatus.agy.protocol import Quota, decode_payload
from termstatus.agy.statusline import (
    _format_quota_label,
    _format_quota_reset_duration,
    _thinking_cellular_graph,
    display_width,
    git_branch,
    render_statusline,
    strip_ansi,
)
from termstatus.agy.term_colors import fullness_icon, meter_color
from termstatus.git_status import VcsState, parse_git_status
from termstatus.main import main
from termstatus.segments.constants import AMBER, BLUE, CYAN, DIM, GREEN, MAGENTA, ORANGE, RED, RESET, YELLOW

FULL_PAYLOAD = {
    "agent_state": "working",
    "cwd": "/work/repo",
    "model": {"display_name": "GPT-5.6 (high)", "effort": "high"},
    "execution_mode": "autonomous",
    "plan": {"tier": "full"},
    "sandbox": {"enabled": True, "allow_network": False},
    "vim_mode": "insert",
    "context_window": {"remaining_percentage": 82},
    "quota": {
        "codex-5h": {"remaining_fraction": 0.50, "reset_in_seconds": 1800},
        "codex-weekly": {"remaining_percentage": 10, "reset_in_seconds": 7200},
    },
    "cost": {"estimated": 0.01},
    "vcs": {
        "branch": "feature/renderer",
        "dirty": True,
        "upstream": "origin/feature/renderer",
        "ahead": 2,
        "behind": 1,
    },
    "tasks": [{"id": "one"}, {"id": "two"}, {"id": "three"}],
    "pending_input_count": 2,
    "confirmation_pending": True,
    "artifacts": [{"id": "one"}],
    "terminal_width": 160,
}


def rendered(raw: Mapping[str, object], vcs: VcsState | None = None) -> list[str]:
    return strip_ansi(render_statusline(decode_payload(raw), vcs)).splitlines()


def _has_osc8_link(output: str, url: str, label: str) -> bool:
    pattern = (
        rf"\x1b\]8;[^;]*;{re.escape(url)}\x1b\\(?:\x1b\[[0-9;]*m)*{re.escape(label)}(?:\x1b\[[0-9;]*m)*\x1b\]8;;\x1b\\"
    )
    return re.search(pattern, output) is not None


def test_wide_render_uses_independent_semantic_bands() -> None:
    lines = rendered(FULL_PAYLOAD)

    assert len(lines) == 6
    assert all(" • " not in line for line in lines)
    assert lines[0] == "✨ full ✨"
    assert all(
        expected in lines[1]
        for expected in (
            "[▶ working] [I]",
            "GPT-5.6",
            "high",
            "autonomous",
            "sandbox:no-net",
        )
    )
    assert "full" not in lines[1]
    assert "think:" not in lines[1]
    assert "vim:" not in lines[1]
    assert "plan:" not in lines[1]

    assert "/work/repo" in lines[2]
    assert "feature/renderer" not in lines[2]

    assert "<feature/renderer → origin/feature/renderer>" in lines[3]
    assert "!" in lines[3]
    assert "↑2" in lines[3] and "↓1" in lines[3]

    assert "82% ctx" in lines[4]
    assert "5h ◕ 50%" in lines[4]
    assert "7d ◔ 10%" in lines[4]
    assert lines[4].index("5h ◕ 50%") < lines[4].index("7d ◔ 10%")
    assert "$0.01" in lines[4]
    assert "full" not in lines[4]
    assert "plan:" not in lines[4]

    assert lines[5].startswith("confirm")
    assert "tasks:3" in lines[5] and "input:2" in lines[5]
    assert "artifacts:" not in "\n".join(lines)


def test_artifacts_decoded_but_omitted_from_rendered_output() -> None:
    raw = {"agent_state": "idle", "artifacts": [{"id": "one"}, {"id": "two"}], "terminal_width": 120}
    payload = decode_payload(raw)
    assert payload.artifact_count == 2
    lines = rendered(raw)
    assert lines == ["[⏸ idle] [🚫 !vim]"]
    assert "artifacts" not in "\n".join(lines)


@pytest.mark.parametrize("width", [40, 60, 80, 120, 160])
def test_responsive_table_never_exceeds_terminal_width(width: int) -> None:
    lines = rendered({**FULL_PAYLOAD, "terminal_width": width})

    assert len(lines) >= 2
    assert lines[0] == "✨ full ✨"
    assert "working" in lines[1]
    assert all(display_width(line) <= width for line in lines)


def test_quota_row_layout_without_brackets() -> None:
    payload = {
        "cwd": "/work/repo",
        "quota": {
            "gemini-5h": {"remaining_percentage": 81, "reset_in_seconds": 1800},
            "gemini-weekly": {"remaining_percentage": 10, "reset_in_seconds": 7200},
        },
        "terminal_width": 160,
    }
    lines = rendered(payload)

    assert len(lines) == 3
    assert "/work/repo" in lines[1]
    assert "5h ● 81% ↻ 30m 7d ◔ 10% ↻ 2h" in lines[2]
    assert "[" not in lines[2] and "]" not in lines[2]

    solo_payload = {
        "cwd": "/work/repo",
        "quota": {
            "gemini-5h": {"remaining_percentage": 81, "reset_in_seconds": 1800},
        },
        "terminal_width": 160,
    }
    solo_lines = rendered(solo_payload)

    assert len(solo_lines) == 3
    assert "/work/repo" in solo_lines[1]
    assert "5h ● 81% ↻ 30m" in solo_lines[2]
    assert "[" not in solo_lines[2] and "]" not in solo_lines[2]


def test_narrow_render_omits_lower_priority_slots_and_splits_overflow_quotas() -> None:
    lines = rendered({**FULL_PAYLOAD, "terminal_width": 35})

    assert lines[0] == "✨ full ✨"
    assert "[▶ working] [I]" in lines[1]
    assert "GPT-5.6" in lines[1]
    assert "autonomous" not in lines[1] and "sandbox:no-net" not in lines[1] and "full" not in lines[1]
    assert all(display_width(line) <= 35 for line in lines)
    plain = "\n".join(lines)
    assert "5h ◕ 50%" in plain
    assert "7d ◔ 10%" in plain
    # 7d quota splits onto a continuation usage row aligned beneath 5h at width 35
    usage_idx = next(idx for idx, line in enumerate(lines) if "82% ctx" in line)
    assert "5h ◕ 50%" in lines[usage_idx]
    assert "7d ◔ 10%" in lines[usage_idx + 1]
    assert "full" not in lines[usage_idx]
    assert display_width(lines[usage_idx][: lines[usage_idx].index("5h")]) == display_width(
        lines[usage_idx + 1][: lines[usage_idx + 1].index("7d")]
    )


def test_payload_display_text_cannot_inject_terminal_controls_or_rows() -> None:
    output = render_statusline(
        decode_payload(
            {
                "agent_state": "working\x1b[41m",
                "cwd": "/work\nrepo",
                "model": {"display_name": "model\x1b]8;;bad\x1b\\"},
                "quota": {"quota\nname\x1b[41m": {"remaining_percentage": 50}},
                "terminal_width": 160,
            }
        ),
        VcsState("branch\nname\x1b[41m", True, True),
    )

    assert output.count("\n") == 3
    assert "\x1b[41m" not in output
    assert "\r" not in output


def test_disabled_sandbox_is_hidden() -> None:
    assert "sandbox:off" not in "\n".join(rendered({"sandbox": {"enabled": False}, "terminal_width": 160}))


def test_enabled_sandbox_is_rendered() -> None:
    assert "sandbox:net" in "\n".join(
        rendered({"sandbox": {"enabled": True, "allow_network": True}, "terminal_width": 160})
    )
    assert "sandbox:no-net" in "\n".join(
        rendered({"sandbox": {"enabled": True, "allow_network": False}, "terminal_width": 160})
    )


@pytest.mark.parametrize(
    ("dirty", "untracked", "flag"),
    [(True, False, "[!]"), (False, True, "[?]"), (False, False, "[✓]")],
)
def test_detached_repository_shows_detached_state_with_status_flag(dirty: bool, untracked: bool, flag: str) -> None:
    line = render_statusline(
        decode_payload({"terminal_width": 80}),
        VcsState(None, dirty, True, untracked=untracked, commit="113285f1a6ea58a80bde1e59f5d626779fd6180a"),
    )

    stripped = strip_ansi(line)
    assert "(detached@113285f)" in stripped
    assert flag in stripped
    assert "dirty" not in stripped


def test_quota_without_reset_is_rendered() -> None:
    assert "quota ◕ 50%" in "\n".join(rendered({"quota": {"quota": {"remaining_percentage": 50}}}))


def test_decoded_quotas_are_immutable_and_use_time_delta_resets() -> None:
    quota = decode_payload({"quota": {"five-hour": {"remaining_percentage": 50, "reset_in_seconds": 1800}}}).quotas[
        "five-hour"
    ]

    assert quota == Quota(remaining=50, reset_in=TimeDelta(minutes=30))
    with pytest.raises(TypeError):
        cast(MutableMapping[str, Quota], decode_payload({}).quotas)["new"] = quota
    with pytest.raises(FrozenInstanceError):
        field = "remaining"
        setattr(quota, field, 0)


def test_missing_optional_fields_omit_empty_rows_and_sensitive_fields() -> None:
    lines = rendered(
        {
            "agent_state": "idle",
            "email": "person@example.com",
            "transcript_path": "/private/transcript",
            "product": "antigravity",
            "version": "9.9.9",
        }
    )

    assert lines == ["[⏸ idle] [🚫 !vim]"]
    assert "person@example.com" not in "\n".join(lines)


def test_state_icon_inside_brackets() -> None:
    assert "[⏸ idle]" in rendered({"agent_state": "idle"})[0]
    assert "[▶ working]" in rendered({"agent_state": "working"})[0]
    assert "[🧠 thinking]" in rendered({"agent_state": "thinking"})[0]


def test_reasoning_precedence_is_model_effort_then_reasoning_then_top_level() -> None:
    assert decode_payload({"model": {"effort": "high", "reasoning_effort": "medium"}, "effort": "low"}).effort == "high"
    assert decode_payload({"model": {"reasoning_effort": "medium"}, "effort": "low"}).effort == "medium"
    assert decode_payload({"effort": "low"}).effort == "low"


def test_live_agy_payload_field_aliases() -> None:
    payload = decode_payload(
        {
            "cycle_mode": "accept-edits",
            "vim": {"mode": "INSERT"},
            "tool_confirmation_pending": True,
        }
    )
    assert payload.execution_mode == "accept-edits"
    assert payload.vim_mode == "INSERT"
    assert payload.confirmation_pending is True

    # Precedence checks
    assert (
        decode_payload({"execution_mode": "auto", "cycle_mode": "accept-edits", "mode": "ask"}).execution_mode == "auto"
    )
    assert decode_payload({"cycle_mode": "accept-edits", "mode": "ask"}).execution_mode == "accept-edits"
    assert decode_payload({"mode": "ask"}).execution_mode == "ask"
    assert decode_payload({"vim_mode": "normal", "vim": {"mode": "INSERT"}}).vim_mode == "normal"
    assert (
        decode_payload({"confirmation_pending": False, "tool_confirmation_pending": True}).confirmation_pending is False
    )
    assert (
        decode_payload({"tool_confirmation_pending": False, "confirmation": {"pending": True}}).confirmation_pending
        is False
    )
    assert decode_payload({"confirmation": {"pending": True}}).confirmation_pending is True


def test_activity_task_count_never_invents_a_total() -> None:
    line = "\n".join(rendered({"tasks": 3, "terminal_width": 80}))

    assert "tasks:3" in line
    assert "/" not in line


def test_malformed_json_renders_visible_error_token(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("TERMSTATUS_DEBUG", raising=False)
    monkeypatch.setattr(sys, "stdin", io.StringIO("not json"))

    render_from_stdin()

    captured = capsys.readouterr()
    assert strip_ansi(captured.out) == "[statusline:err]\n"
    assert RED in captured.out
    assert captured.err == ""


def test_malformed_json_prints_traceback_when_debug_enabled(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TERMSTATUS_DEBUG", "1")
    monkeypatch.setattr(sys, "stdin", io.StringIO("not json"))

    render_from_stdin()

    captured = capsys.readouterr()
    assert strip_ansi(captured.out) == "[statusline:err]\n"
    assert "JSONDecodeError" in captured.err


def test_main_dispatches_antigravity_render_without_subprocess(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "argv", ["statusline", "antigravity", "render"])
    monkeypatch.setattr(sys, "stdin", io.StringIO("not json"))

    with patch("termstatus.git_status.asyncio.create_subprocess_exec") as create_process:
        main()

    assert strip_ansi(capsys.readouterr().out) == "[statusline:err]\n"
    create_process.assert_not_called()


def test_huge_valid_json_numbers_render_without_throwing(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    huge = 10**1000
    monkeypatch.setattr(
        sys,
        "stdin",
        io.StringIO(
            json.dumps(
                {
                    "terminal_width": huge,
                    "context_window": {"remaining_percentage": huge},
                    "quota": {"quota": {"remaining_percentage": huge}},
                }
            )
        ),
    )

    render_from_stdin()

    assert "[⏸ idle]" in strip_ansi(capsys.readouterr().out)


def test_resolution_error_uses_payload_branch_and_dirty_fallback_only(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        sys,
        "stdin",
        io.StringIO('{"cwd":"/work/repo","vcs":{"branch":"payload","dirty":true,"upstream":"stale","ahead":2}}'),
    )
    with patch("termstatus.agy.cli.resolve_vcs", new=AsyncMock(side_effect=RuntimeError)):
        render_from_stdin()

    output = strip_ansi(capsys.readouterr().out)
    assert "payload" in output
    assert "\uf06a" in output or "!" in output
    assert "stale" not in output and "ahead:2" not in output


def test_parse_porcelain_v2_and_renders_github_origin_as_osc8_link() -> None:
    vcs = parse_git_status(
        b"# branch.oid abc123\n# branch.head feature/demo\n# branch.upstream origin/feature/demo\n# branch.ab +2 -1\n1 .M N... 100644 100644 100644 abc abc file.py\n"
    )

    assert vcs == VcsState("feature/demo", True, True, "origin/feature/demo", 2, 1, commit="abc123")
    line = render_statusline(
        decode_payload({"terminal_width": 160}),
        VcsState("feature/demo", False, True, "origin/feature/demo", 2, 1, "git@github.com:stripe/example.git"),
    )
    assert _has_osc8_link(line, "https://github.com/stripe/example", "feature/demo")


def test_parse_porcelain_v2_detached_head_extracts_commit_and_renders_link() -> None:
    vcs = parse_git_status(b"# branch.oid 113285f1a6ea58a80bde1e59f5d626779fd6180a\n# branch.head (detached)\n")

    assert vcs == VcsState(None, False, True, commit="113285f1a6ea58a80bde1e59f5d626779fd6180a")
    line = render_statusline(
        decode_payload({"terminal_width": 160}),
        VcsState(
            None,
            False,
            True,
            origin_url="git@github.com:stripe/example.git",
            commit="113285f1a6ea58a80bde1e59f5d626779fd6180a",
        ),
    )
    assert _has_osc8_link(
        line,
        "https://github.com/stripe/example/commit/113285f1a6ea58a80bde1e59f5d626779fd6180a",
        "113285f",
    )
    assert "(detached@" in line
    assert "[✓]" in strip_ansi(line)


def test_fallback_vcs_preserves_untracked_state() -> None:
    payload = decode_payload({"vcs": {"branch": "feature/fallback", "dirty": False, "untracked": True}})
    vcs = fallback_vcs(payload)
    assert vcs is not None
    assert vcs.untracked is True


def test_osc8_git_branch_uses_only_visible_width_when_fitting_slots() -> None:
    vcs = VcsState("界界", False, True, origin_url="git@github.com:stripe/example.git")

    assert display_width(git_branch(vcs) or "") == 10
    assert "界界" in render_statusline(decode_payload({"terminal_width": 10}), vcs)


def test_branch_status_icons() -> None:
    clean = git_branch(VcsState("main", False, True))
    assert clean is not None
    assert "\x1b[35m" in clean  # Magenta branch
    assert "\x1b[32m" in clean  # Green clean icon
    assert "✓" in clean
    assert "[" in clean and "]" in clean

    dirty = git_branch(VcsState("main", True, True))
    assert dirty is not None
    assert "\x1b[35m" in dirty  # Magenta branch
    assert "\x1b[33m" in dirty  # Yellow dirty icon
    assert "!" in dirty
    assert "[" in dirty and "]" in dirty

    complex_vcs = git_branch(VcsState("feature", True, True, ahead=3, behind=1, rebase=True, untracked=True))
    assert complex_vcs is not None
    assert "REBASE" in complex_vcs
    assert "!" in complex_vcs
    assert "?" in complex_vcs
    assert "[! ?]" in strip_ansi(git_branch(VcsState("both", True, True, untracked=True)) or "")
    assert "↑3" in complex_vcs
    assert "↓1" in complex_vcs


def test_branch_pairing_format() -> None:
    paired = git_branch(VcsState("main", False, True, upstream="origin/main"))
    assert paired is not None
    assert "<main → origin/main>" in strip_ansi(paired)
    assert "\x1b[35m" in paired  # Magenta local branch
    assert "\x1b[36m" in paired  # Cyan remote branch
    assert "[✓]" in strip_ansi(paired)

    unpaired = git_branch(VcsState("feature/local", True, True))
    assert unpaired is not None
    assert "<" not in strip_ansi(unpaired) and "→" not in strip_ansi(unpaired)
    assert "feature/local [!]" in strip_ansi(unpaired)


def test_3p_quotas_filtered_and_quota_meters_formatted() -> None:
    lines = rendered(
        {
            "quota": {
                "3p-5h": {"remaining_percentage": 100},
                "3p-weekly": {"remaining_percentage": 100},
                "gemini-5h": {"remaining_percentage": 97},
                "gemini-weekly": {"remaining_percentage": 84},
            },
            "terminal_width": 160,
        }
    )
    plain = "\n".join(lines)
    assert "3p-5h" not in plain
    assert "3p-weekly" not in plain
    assert "capacity:" not in plain
    assert "5h ● 97%" in lines[1]
    assert "7d ● 84%" in lines[1]
    assert "[" not in lines[1] and "]" not in lines[1]


def test_format_quota_label_preserves_tier_and_normalizes_intervals() -> None:
    assert _format_quota_label("gemini-pro-weekly") == "pro-7d"
    assert _format_quota_label("pro-weekly") == "pro-7d"
    assert _format_quota_label("gemini-5h") == "5h"
    assert _format_quota_label("gemini-weekly") == "7d"
    assert _format_quota_label("codex-5h") == "5h"
    assert _format_quota_label("codex-weekly") == "7d"
    assert _format_quota_label("pro-5h") == "pro-5h"
    assert _format_quota_label("gemini-pro-5h") == "pro-5h"
    assert _format_quota_label("3p-5h") is None
    assert _format_quota_label("3p_weekly") is None
    assert _format_quota_label("3p:daily") is None
    assert _format_quota_label("user-limit") == "limit"
    assert _format_quota_label("quota") == "quota"


def test_format_quota_reset_duration(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _format_quota_reset_duration(None) is None
    assert _format_quota_reset_duration(TimeDelta(seconds=0)) is None
    assert _format_quota_reset_duration(TimeDelta(seconds=-1)) is None

    assert (
        strip_ansi(_format_quota_reset_duration(TimeDelta(days=5, hours=6, minutes=12, days_assumed_24h_ok=True)) or "")
        == "↻ 5d6h"
    )
    assert (
        strip_ansi(_format_quota_reset_duration(TimeDelta(days=5, hours=0, minutes=12, days_assumed_24h_ok=True)) or "")
        == "↻ 5d"
    )
    assert strip_ansi(_format_quota_reset_duration(TimeDelta(hours=2, minutes=15)) or "") == "↻ 2h15m"
    assert strip_ansi(_format_quota_reset_duration(TimeDelta(hours=2)) or "") == "↻ 2h"
    assert strip_ansi(_format_quota_reset_duration(TimeDelta(minutes=45)) or "") == "↻ 45m"
    assert strip_ansi(_format_quota_reset_duration(TimeDelta(seconds=30)) or "") == "↻ 1m"

    monkeypatch.setenv("TERMSTATUS_NO_ICONS", "1")
    assert strip_ansi(_format_quota_reset_duration(TimeDelta(hours=2, minutes=15)) or "") == "↻ 2h15m"
    monkeypatch.delenv("TERMSTATUS_NO_ICONS", raising=False)

    short_reset = _format_quota_reset_duration(TimeDelta(seconds=1800))
    assert short_reset is not None
    assert CYAN in short_reset

    long_reset = _format_quota_reset_duration(TimeDelta(seconds=1801))
    assert long_reset is not None
    assert DIM in long_reset


def test_quota_labels_disambiguate_multiple_buckets_sharing_interval() -> None:
    lines = rendered(
        {
            "quota": {
                "gemini-weekly": {"remaining_percentage": 80},
                "gemini-pro-weekly": {"remaining_percentage": 50},
            },
            "terminal_width": 160,
        }
    )
    plain = "\n".join(lines)
    assert "gemini-7d " in plain
    assert "pro-7d " in plain
    assert not re.search(r"(?<![-\w])7d ", plain)

    lines = rendered(
        {
            "quota": {
                "gemini-weekly": {"remaining_percentage": 80},
                "pro-weekly": {"remaining_percentage": 50},
            },
            "terminal_width": 160,
        }
    )
    plain = "\n".join(lines)
    assert "gemini-7d " in plain
    assert "pro-7d " in plain

    lines = rendered(
        {
            "quota": {
                "gemini-weekly": {"remaining_percentage": 80},
            },
            "terminal_width": 160,
        }
    )
    plain = "\n".join(lines)
    assert re.search(r"(?<![-\w])7d ", plain) is not None
    assert "gemini-7d" not in plain

    lines = rendered(
        {
            "quota": {
                "gemini-5h": {"remaining_percentage": 80},
            },
            "terminal_width": 160,
        }
    )
    plain = "\n".join(lines)
    assert re.search(r"(?<![-\w])5h ", plain) is not None
    assert "gemini-5h" not in plain

    lines = rendered(
        {
            "quota": {
                "gemini-5h": {"remaining_percentage": 80},
                "gemini-pro-5h": {"remaining_percentage": 50},
            },
            "terminal_width": 160,
        }
    )
    plain = "\n".join(lines)
    assert "gemini-5h " in plain
    assert "pro-5h " in plain


def test_model_name_strips_effort_case_insensitively(monkeypatch: pytest.MonkeyPatch) -> None:
    lines = rendered(
        {
            "model": {"display_name": "Gemini 3.8 Flash (Medium)"},
            "effort": "medium",
            "terminal_width": 160,
        }
    )
    assert "Gemini 3.8 Flash" in lines[0]
    assert "🧠 ▁▂▄▆█ medium" in lines[0]
    assert "think:" not in lines[0]
    assert "Gemini 3.8 Flash (Medium)" not in lines[0]

    monkeypatch.setenv("TERMSTATUS_NO_ICONS", "1")
    no_icon_lines = rendered(
        {
            "model": {"display_name": "Gemini 3.8 Flash (Medium)"},
            "effort": "medium",
            "terminal_width": 160,
        }
    )
    assert "Gemini 3.8 Flash medium" in no_icon_lines[0]
    assert "think:" not in no_icon_lines[0]
    assert "🧠" not in no_icon_lines[0]


def test_model_id_preferred_over_display_name() -> None:
    preferred = decode_payload({"model": {"id": "claude-opus-4-6", "display_name": "Claude Opus 4.6"}})
    assert preferred.model == "claude-opus-4-6"

    for model_obj in (
        {"display_name": "Claude Opus 4.6"},
        {"id": "", "display_name": "Claude Opus 4.6"},
        {"id": "   ", "display_name": "Claude Opus 4.6"},
        {"id": None, "display_name": "Claude Opus 4.6"},
    ):
        fallback = decode_payload({"model": model_obj})
        assert fallback.model == "Claude Opus 4.6"


@pytest.mark.parametrize(
    ("vim_mode", "expected_char", "expected_color"),
    [
        ("insert", "I", GREEN),
        ("INSERT", "I", GREEN),
        ("i", "I", GREEN),
        ("normal", "N", CYAN),
        ("n", "N", CYAN),
        ("visual", "V", MAGENTA),
        ("v", "V", MAGENTA),
        ("v-line", "V", MAGENTA),
        ("v-block", "V", MAGENTA),
        ("replace", "R", RED),
        ("r", "R", RED),
        ("command", "C", YELLOW),
        ("c", "C", YELLOW),
        ("select", "S", DIM),
    ],
)
def test_vim_mode_compact_badge_and_no_icons_fallback(
    monkeypatch: pytest.MonkeyPatch, vim_mode: str, expected_char: str, expected_color: str
) -> None:
    raw = {"agent_state": "idle", "vim_mode": vim_mode, "terminal_width": 120}
    ansi = render_statusline(decode_payload(raw), None)
    assert f"{expected_color}[{expected_char}]{RESET}" in ansi
    assert strip_ansi(ansi) == f"[⏸ idle] [{expected_char}]"

    monkeypatch.setenv("TERMSTATUS_NO_ICONS", "1")
    ansi_no_icons = render_statusline(decode_payload(raw), None)
    assert f"{expected_color}[{expected_char}]{RESET}" in ansi_no_icons
    assert strip_ansi(ansi_no_icons) == f"[idle] [{expected_char}]"


@pytest.mark.parametrize("vim_mode", [None, "", "   "])
def test_missing_vim_mode_renders_red_warning_badge(monkeypatch: pytest.MonkeyPatch, vim_mode: str | None) -> None:
    raw: dict[str, object] = {"agent_state": "idle", "terminal_width": 120}
    if vim_mode is not None:
        raw["vim_mode"] = vim_mode
    ansi = render_statusline(decode_payload(raw), None)
    assert f"{RED}[🚫 !vim]{RESET}" in ansi
    assert strip_ansi(ansi) == "[⏸ idle] [🚫 !vim]"

    monkeypatch.setenv("TERMSTATUS_NO_ICONS", "1")
    ansi_no_icons = render_statusline(decode_payload(raw), None)
    assert f"{RED}[!vim]{RESET}" in ansi_no_icons
    assert strip_ansi(ansi_no_icons) == "[idle] [!vim]"


@pytest.mark.parametrize(
    ("mode", "expected_icon", "expected_fallback"),
    [
        ("accept-edits", "📝", "edits"),
        ("ACCEPT-EDITS", "📝", "edits"),
    ],
)
def test_state_badge_execution_modes_and_no_icons_fallback(
    monkeypatch: pytest.MonkeyPatch,
    mode: str,
    expected_icon: str,
    expected_fallback: str,
) -> None:
    raw = {"agent_state": "idle", "execution_mode": mode, "terminal_width": 120}
    assert rendered(raw) == [f"[⏸ idle {expected_icon}] [🚫 !vim]"]

    tool_raw = {"agent_state": "tool_use", "execution_mode": mode, "terminal_width": 120}
    assert rendered(tool_raw) == [f"[🔧 tool_use {expected_icon}] [🚫 !vim]"]

    monkeypatch.setenv("TERMSTATUS_NO_ICONS", "1")
    assert rendered(raw) == [f"[idle {expected_fallback}] [!vim]"]
    assert rendered(tool_raw) == [f"[tool_use {expected_fallback}] [!vim]"]


@pytest.mark.parametrize(
    ("mode", "expected_icon_text", "expected_fallback_text", "expected_color"),
    [
        ("auto", "⚡ auto", "⚡ auto", AMBER),
        ("plan", "☰ plan", "☰ plan", BLUE),
        ("custom-mode", "custom-mode", "custom-mode", DIM),
    ],
)
def test_execution_mode_styling_and_no_icons_fallback(
    monkeypatch: pytest.MonkeyPatch,
    mode: str,
    expected_icon_text: str,
    expected_fallback_text: str,
    expected_color: str,
) -> None:
    raw = {"agent_state": "idle", "execution_mode": mode, "terminal_width": 120}
    ansi = render_statusline(decode_payload(raw), None)
    assert f"{expected_color}{expected_icon_text}{RESET}" in ansi
    assert expected_icon_text in strip_ansi(ansi)

    monkeypatch.setenv("TERMSTATUS_NO_ICONS", "1")
    ansi_no_icons = render_statusline(decode_payload(raw), None)
    assert f"{expected_color}{expected_fallback_text}{RESET}" in ansi_no_icons
    assert expected_fallback_text in strip_ansi(ansi_no_icons)


def test_plan_tier_shown_as_striped_first_line_for_new_session_and_hidden_once_active(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    new_session_raw = {
        "agent_state": "idle",
        "conversation_id": "",
        "session_id": "",
        "context_window": {
            "remaining_percentage": 100,
            "total_input_tokens": 0,
            "total_output_tokens": 0,
        },
        "quota": {"gemini-5h": {"remaining_percentage": 80}},
        "cost": {"estimated": 0.12},
        "plan_tier": "Google AI Pro",
        "terminal_width": 120,
    }
    payload = decode_payload(new_session_raw)
    assert payload.is_new_session is True
    wide = render_statusline(payload, None)
    wide_lines = strip_ansi(wide).splitlines()
    assert wide_lines[0] == "✨ Google AI Pro ✨"
    assert "[⏸ idle]" in wide_lines[1]
    assert "$0.12" in wide_lines[2]
    assert "Google AI Pro" not in wide_lines[1]
    assert "Google AI Pro" not in wide_lines[2]
    # Striped across multiple ANSI colors on the banner line
    banner_ansi = wide.splitlines()[0]
    assert "\x1b[1;38;5;75mG" in banner_ansi
    assert "\x1b[1;31mo" in banner_ansi
    assert "\x1b[1;33mo" in banner_ansi
    assert "\x1b[1;32mg" in banner_ansi

    monkeypatch.setenv("TERMSTATUS_NO_ICONS", "1")
    no_icons_lines = rendered(new_session_raw)
    assert no_icons_lines[0] == "★ Google AI Pro ★"
    monkeypatch.delenv("TERMSTATUS_NO_ICONS")

    for active_override in (
        {"conversation_id": "conv-123"},
        {"session_id": "sess-456"},
        {"context_window": {"remaining_percentage": 95, "total_input_tokens": 10, "total_output_tokens": 0}},
        {"context_window": {"remaining_percentage": 95, "total_input_tokens": 0, "total_output_tokens": 5}},
    ):
        active_payload = decode_payload({**new_session_raw, **active_override})
        assert active_payload.is_new_session is False
        active_lines = rendered({**new_session_raw, **active_override})
        assert "[⏸ idle]" in active_lines[0]
        assert "Google AI Pro" not in "\n".join(active_lines)


def test_standard_payload_row0_fits_under_80_cols_at_width_120() -> None:
    standard = {
        "agent_state": "idle",
        "cwd": "/work/repo",
        "model": {"display_name": "Gemini 4 Neon (Medium)", "effort": "medium"},
        "cycle_mode": "accept-edits",
        "sandbox": {"enabled": False},
        "plan_tier": "Google AI Pro",
        "vim": {"mode": "INSERT"},
        "context_window": {"remaining_percentage": 100},
        "quota": {
            "gemini-5h": {"remaining_fraction": 0.03, "reset_in_seconds": 12044},
            "gemini-weekly": {"remaining_fraction": 0.51, "reset_in_seconds": 580844},
        },
        "terminal_width": 120,
    }
    lines = rendered(standard)
    assert lines[0] == "✨ Google AI Pro ✨"
    assert display_width(lines[1]) < 80
    assert "[⏸ idle 📝] [I]" in lines[1]
    assert "Gemini 4 Neon" in lines[1]
    assert "edits" not in lines[1]
    assert "Google AI Pro" not in lines[1]
    assert "Google AI Pro" not in lines[3]
    assert "5h ○ 3% ↻ 3h20m" in lines[3]
    assert "7d ◕ 51% ↻ 6d17h" in lines[3]


def test_directory_shortening_and_link() -> None:
    home = str(Path.home())
    chezmoi_cwd = f"{home}/.local/share/chezmoi"
    raw_wide = render_statusline(decode_payload({"cwd": chezmoi_cwd, "terminal_width": 160}), None)
    assert "~/.local/share/chezmoi" in strip_ansi(raw_wide).splitlines()[1]
    assert _has_osc8_link(raw_wide, f"file://{chezmoi_cwd}", "~/.local/share/chezmoi")

    # Full-width directory band keeps ~/.local/share/chezmoi unshortened at width 60
    raw_60 = render_statusline(
        decode_payload(
            {
                "cwd": chezmoi_cwd,
                "model": {"display_name": "Gemini 4 Neon (Medium)", "effort": "medium"},
                "terminal_width": 60,
            }
        ),
        None,
    )
    assert "~/.local/share/chezmoi" in strip_ansi(raw_60).splitlines()[1]
    assert f"file://{chezmoi_cwd}\x1b\\" in raw_60

    # Deep nested path applies fish-style shortening when exceeding terminal width, preserving OSC-8 target
    long_cwd = f"{home}/workspace/very-long-org-name/monorepo-project/packages/deeply-nested-service"
    for width in (60, 80, 120):
        raw_long = render_statusline(
            decode_payload(
                {
                    "cwd": long_cwd,
                    "model": {"display_name": "Gemini 4 Neon (Medium)", "effort": "medium"},
                    "context_window": {"remaining_percentage": 100},
                    "quota": {"gemini-5h": {"remaining_percentage": 50}},
                    "terminal_width": width,
                }
            ),
            None,
        )
        long_lines = strip_ansi(raw_long).splitlines()
        assert len(long_lines) == 3
        assert all(display_width(line) <= width for line in long_lines)
        assert f"file://{long_cwd}\x1b\\" in raw_long
    assert (
        "~/w/v/monorepo-project/packages/deeply-nested-service"
        in strip_ansi(render_statusline(decode_payload({"cwd": long_cwd, "terminal_width": 60}), None)).splitlines()[1]
    )

    # Ultra-long final folder name truncates with ellipsis without wrapping and preserves full OSC-8 hyperlink
    ultra_long_cwd = (
        f"{home}/workspace/org/this-is-an-extremely-long-final-repository-directory-name-for-testing-truncation"
    )
    raw_ultra = render_statusline(
        decode_payload(
            {
                "cwd": ultra_long_cwd,
                "model": {"display_name": "Gemini 4 Neon (Medium)", "effort": "medium"},
                "context_window": {"remaining_percentage": 100},
                "quota": {"gemini-5h": {"remaining_percentage": 50}},
                "terminal_width": 80,
            }
        ),
        None,
    )
    ultra_lines = strip_ansi(raw_ultra).splitlines()
    assert len(ultra_lines) == 3
    assert display_width(ultra_lines[1]) <= 80
    assert ultra_lines[1].endswith("…")
    assert f"file://{ultra_long_cwd}\x1b\\" in raw_ultra


def test_fullness_icon() -> None:
    assert fullness_icon(100) == "●"
    assert fullness_icon(78) == "●"
    assert fullness_icon(75) == "●"
    assert fullness_icon(70) == "◕"
    assert fullness_icon(50) == "◕"
    assert fullness_icon(45) == "◑"
    assert fullness_icon(25) == "◑"
    assert fullness_icon(18) == "◔"
    assert fullness_icon(5) == "◔"
    assert fullness_icon(4) == "○"
    assert fullness_icon(0) == "○"


def test_meter_color_tiers() -> None:
    assert meter_color(95) == GREEN
    assert meter_color(78) == GREEN
    assert meter_color(70) == GREEN
    assert meter_color(60) == YELLOW
    assert meter_color(40) == YELLOW
    assert meter_color(30) == ORANGE
    assert meter_color(18) == ORANGE
    assert meter_color(15) == ORANGE
    assert meter_color(14) == RED
    assert meter_color(10) == RED
    assert meter_color(0) == RED


@pytest.mark.parametrize(
    ("effort", "filled"),
    [
        ("off", 0),
        ("none", 0),
        ("low", 1),
        ("medium", 2),
        ("med", 2),
        ("high", 3),
        ("xhigh", 4),
        ("max", 5),
        ("0", 0),
        ("1", 1),
        ("2", 2),
        ("3", 3),
        ("4", 4),
        ("5", 5),
        ("9", 5),
    ],
)
def test_thinking_cellular_graph(effort: str, filled: int) -> None:
    graph = _thinking_cellular_graph(effort)
    assert strip_ansi(graph) == "▁▂▄▆█"
    assert graph.count("\x1b[36m") == filled
    assert graph.count("\x1b[90m") == 5 - filled


def test_thinking_cellular_graph_invalid_inputs() -> None:
    assert _thinking_cellular_graph(None) == ""
    assert _thinking_cellular_graph("unknown") == ""


def test_resilience_against_malformed_and_extreme_inputs() -> None:
    for bad in (float("nan"), float("inf"), float("-inf")):
        assert meter_color(bad) is not None
        assert fullness_icon(bad) is not None

    raw = {
        "cwd": "///invalid/path/\\//",
        "context_window": {"remaining_percentage": -50},
        "cost": {"estimated": float("inf")},
        "terminal_width": -1,
        "quota": {"": {"remaining_percentage": 999}},
    }
    output = render_statusline(decode_payload(raw), VcsState(None, False, False))
    assert isinstance(output, str)


@pytest.mark.asyncio
async def test_git_probe_is_not_started_without_a_cwd() -> None:
    with patch("termstatus.git_status.asyncio.create_subprocess_exec") as create_process:
        assert await resolve_vcs(decode_payload({"vcs": {"branch": "payload", "dirty": True}})) == VcsState(
            "payload", True, True
        )

    create_process.assert_not_called()
