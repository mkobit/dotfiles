import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from dotfiles_eval.runner import RunnerKind, agy


def test_config_defaults_and_args() -> None:
    cfg = agy.Config()
    assert cfg.to_args() == [
        "--output-format",
        "stream-json",
        "--sandbox",
        "--disable-slash-commands",
        "--print-timeout",
        "600s",
    ]


def test_config_full_options_and_strict_validation(tmp_path: Path) -> None:
    settings_file = tmp_path / "settings.json"
    cfg = agy.Config(
        model="gemini-helium-medium",
        effort=agy.Effort.MEDIUM,
        mode=agy.Mode.AUTO,
        output_format=agy.OutputFormat.STREAM_JSON,
        sandbox=True,
        disable_slash_commands=False,
        print_timeout="120s",
        settings=settings_file,
    )
    assert cfg.to_args() == [
        "--output-format",
        "stream-json",
        "--sandbox",
        "--model",
        "gemini-helium-medium",
        "--effort",
        "medium",
        "--mode",
        "auto",
        "--print-timeout",
        "120s",
        "--settings",
        str(settings_file),
    ]

    with pytest.raises(ValidationError):
        agy.Config.model_validate({"unknown": True})

    with pytest.raises(ValidationError):
        agy.Config.model_validate({"effort": "invalid"})


def test_stream_parser_and_extract_result() -> None:
    lines = [
        json.dumps(
            {
                "event": "init",
                "conversation_id": "conv-1",
                "init": {"cwd": "/tmp/ws", "tools": ["view_file"], "permission_mode": "request-review"},
            }
        ),
        json.dumps(
            {
                "event": "step_update",
                "step_update": {
                    "conversation_id": "conv-1",
                    "step_index": 0,
                    "state": "DONE",
                    "step_type": "user_input",
                },
            }
        ),
        json.dumps(
            {
                "event": "step_update",
                "step_update": {
                    "conversation_id": "conv-1",
                    "step_index": 1,
                    "state": "DONE",
                    "step_type": "agent_response",
                    "text_delta": "OK\n",
                    "duration_seconds": 1.1,
                    "usage": {
                        "input_tokens": 100,
                        "output_tokens": 10,
                        "thinking_tokens": 5,
                        "cache_read_tokens": 50,
                        "total_tokens": 110,
                    },
                },
            }
        ),
        json.dumps(
            {
                "event": "result",
                "result": {
                    "conversation_id": "conv-1",
                    "status": "SUCCESS",
                    "response": "OK\n",
                    "duration_seconds": 1.3,
                    "num_turns": 1,
                    "usage": {
                        "input_tokens": 100,
                        "output_tokens": 10,
                        "thinking_tokens": 5,
                        "cache_read_tokens": 50,
                        "total_tokens": 110,
                    },
                },
            }
        ),
    ]
    events = agy.parse_stream("\n".join(lines) + "\n")
    assert len(events) == 4
    assert isinstance(events[0], agy.InitEvent)
    assert isinstance(events[1], agy.StepUpdateEvent)
    assert isinstance(events[3], agy.ResultEvent)
    result = agy.extract_result(events)
    assert result is not None
    assert result.response == "OK\n"
    assert result.usage.total_tokens == 110


def test_quota_parsing_and_delta() -> None:
    def payload(gemini_weekly: float, third_party_weekly: float) -> str:
        return json.dumps(
            {
                "command": {
                    "name": "usage",
                    "data": {
                        "groups": [
                            {
                                "name": "Gemini Models",
                                "description": "Gemini group",
                                "buckets": [
                                    {
                                        "id": "gemini-weekly",
                                        "name": "Weekly Limit Remaining",
                                        "window": "weekly",
                                        "remaining_fraction": gemini_weekly,
                                        "reset_time": "2026-12-26T22:03:55Z",
                                    }
                                ],
                            },
                            {
                                "name": "Claude and GPT models",
                                "description": "3P group",
                                "buckets": [
                                    {
                                        "id": "3p-5h",
                                        "name": "Five Hour Limit Remaining",
                                        "window": "5h",
                                        "disabled": True,
                                        "remaining_fraction": 1.0,
                                    },
                                    {
                                        "id": "3p-weekly",
                                        "name": "Weekly Limit Remaining",
                                        "window": "weekly",
                                        "remaining_fraction": third_party_weekly,
                                    },
                                ],
                            },
                        ]
                    },
                }
            }
        )

    before = agy.parse_usage_json(payload(0.95, 0.50))
    after = agy.parse_usage_json(payload(0.9425, 0.50))
    assert agy.quota_delta(before, after) == {"gemini-weekly": 0.0075}


def test_runner_kind_values() -> None:
    assert RunnerKind.AGY.value == "agy"
    assert RunnerKind.CODEX.value == "codex"
