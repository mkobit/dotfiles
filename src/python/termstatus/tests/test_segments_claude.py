import pytest

from termstatus.payload import (
    AgentInfo,
    ContextWindowInfo,
    CostInfo,
    EffortInfo,
    ModelInfo,
    StatusLineStdIn,
)
from termstatus.segments.claude import (
    _format_tokens_compact,
    format_context_usage,
    format_model_info,
    format_session_info,
    format_usage,
)
from termstatus.segments.constants import (
    GREEN,
    ORANGE,
    RED,
    YELLOW,
)


class TestFormatTokensCompact:
    def test_small_values(self) -> None:
        assert _format_tokens_compact(0) == "0"
        assert _format_tokens_compact(999) == "999"

    def test_k_suffix(self) -> None:
        assert _format_tokens_compact(1000) == "1k"
        assert _format_tokens_compact(1100) == "1.1k"
        assert _format_tokens_compact(10000) == "10k"
        assert _format_tokens_compact(50000) == "50k"

    def test_m_suffix(self) -> None:
        assert _format_tokens_compact(1000000) == "1M"
        assert _format_tokens_compact(1500000) == "1.5M"


class TestFormatContextUsage:
    @pytest.mark.parametrize(
        ("used_pct", "expected_color"),
        [
            (20.0, GREEN),  # 80% remaining
            (50.0, YELLOW),  # 50% remaining
            (75.0, ORANGE),  # 25% remaining
            (92.0, RED),  # 8% remaining
        ],
    )
    def test_color_by_remaining(self, used_pct: float, expected_color: str) -> None:
        res = format_context_usage(ContextWindowInfo(used_percentage=used_pct))
        assert res is not None
        assert expected_color in " ".join([r.segment.text for r in res])

    def test_remaining_pct_shown(self) -> None:
        res = format_context_usage(ContextWindowInfo(used_percentage=22.0))
        assert res is not None
        assert "78%" in " ".join([r.segment.text for r in res])

    def test_tokens_in_use_shown_without_the_model_window(self) -> None:
        cw = ContextWindowInfo(total_input_tokens=298_700, context_window_size=1_000_000, used_percentage=75.0)
        text = " ".join(r.segment.text for r in format_context_usage(cw))
        assert "25%" in text
        assert "298.7k" in text
        assert "1M" not in text

    def test_placed_on_context_line(self) -> None:
        res = format_context_usage(ContextWindowInfo(used_percentage=50.0))
        assert {r.line for r in res} == {10}


class TestFormatModelInfo:
    def test_model_name_present(self) -> None:
        payload = StatusLineStdIn(model=ModelInfo(display_name="Sonnet 4.6"))
        res = format_model_info(payload)
        assert res is not None
        assert "Sonnet 4.6" in " ".join([r.segment.text for r in res])

    def test_effort_shown(self) -> None:
        payload = StatusLineStdIn(model=ModelInfo(display_name="X"), effort=EffortInfo(level="high"))
        assert "high" in " ".join([r.segment.text for r in format_model_info(payload)])

    @pytest.mark.parametrize("enabled", [True, False])
    def test_fast_mode_shown_only_when_on(self, enabled: bool) -> None:
        payload = StatusLineStdIn.from_dict({"fast_mode": enabled})
        assert ("fast" in " ".join(r.segment.text for r in format_model_info(payload))) is enabled

    def test_agent_name_present(self) -> None:
        payload = StatusLineStdIn(
            model=ModelInfo(display_name="X"),
            agent=AgentInfo(name="my-agent"),
        )
        res = format_model_info(payload)
        assert res is not None
        assert "my-agent" in " ".join([r.segment.text for r in res])


class TestFormatSessionInfo:
    def test_session_id_hash_not_shown(self) -> None:
        payload = StatusLineStdIn(session_id="abc123def456")
        res = format_session_info(payload)
        assert res == []

    def test_timer_formatted(self) -> None:
        payload = StatusLineStdIn(cost=CostInfo(total_duration_ms=3_661_000))
        res = format_session_info(payload)
        assert res is not None
        assert "01:01:01" in " ".join([r.segment.text for r in res])

    def test_returns_none_with_no_data(self) -> None:
        res = format_session_info(StatusLineStdIn())
        assert res == []


class TestFormatUsage:
    def test_cost_shown(self) -> None:
        payload = StatusLineStdIn(cost=CostInfo(total_cost_usd=1.23))
        res = format_usage(payload)
        assert res is not None
        assert "1.23" in " ".join([r.segment.text for r in res])

    def test_returns_none_when_zero(self) -> None:
        payload = StatusLineStdIn(cost=CostInfo(total_cost_usd=0.0))
        res = format_usage(payload)
        assert res == []

    def test_placed_on_usage_line(self) -> None:
        payload = StatusLineStdIn(cost=CostInfo(total_cost_usd=0.5))
        res = format_usage(payload)
        assert res is not None
        assert (res[0].line if res else None) == 9

    def test_limits_replace_cost(self) -> None:
        payload = StatusLineStdIn.from_dict(
            {"cost": {"total_cost_usd": 8.26}, "rate_limits": {"five_hour": {"used_percentage": 37}}}
        )
        text = " ".join(r.segment.text for r in format_usage(payload))
        assert "63%" in text
        assert "7d" not in text
        assert "8.26" not in text
