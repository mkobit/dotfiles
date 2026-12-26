import json

import pytest
from pydantic import ValidationError

from dotfiles_eval.runner import agy


def test_agy_runs_in_its_sandbox_by_default() -> None:
    assert "--sandbox" in agy.Config().to_args()


@pytest.mark.parametrize("options", [{"unknown": True}, {"effort": "invalid"}])
def test_unknown_options_are_rejected(options: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        agy.Config.model_validate(options)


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
