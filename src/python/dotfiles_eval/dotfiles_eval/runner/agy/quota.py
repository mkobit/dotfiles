"""Token usage and quota models for Antigravity CLI."""

import json
import subprocess
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class TokenUsage(BaseModel):
    """Token counts emitted by `agy` step updates and final results."""

    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    input_tokens: int
    output_tokens: int
    thinking_tokens: int
    cache_read_tokens: int
    total_tokens: int


class QuotaBucket(BaseModel):
    """One quota bucket reported by `agy usage --json`."""

    model_config = ConfigDict(strict=True, extra="ignore", frozen=True)

    id: str
    name: str
    window: str
    remaining_fraction: float
    reset_time: datetime | None = None
    disabled: bool = False
    description: str | None = None


class QuotaGroup(BaseModel):
    """A model family group and its quota buckets."""

    model_config = ConfigDict(strict=True, extra="ignore", frozen=True)

    name: str
    description: str
    buckets: list[QuotaBucket]


class QuotaSnapshot(BaseModel):
    """Parsed quota state from `agy usage --json`."""

    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    groups: list[QuotaGroup]

    def by_bucket_id(self) -> dict[str, QuotaBucket]:
        """Return all buckets indexed by their stable bucket ID."""
        return {bucket.id: bucket for group in self.groups for bucket in group.buckets}


def parse_usage_json(raw: str | bytes) -> QuotaSnapshot:
    """Parse `agy usage --json` output into a validated quota snapshot."""
    payload = json.loads(raw)
    data = payload["command"]["data"]
    return QuotaSnapshot.model_validate_json(json.dumps({"groups": data["groups"]}))


def read_quota(env: dict[str, str], *, timeout: int = 30) -> QuotaSnapshot | None:
    """Query `agy usage --json`, returning None if unavailable."""
    result = subprocess.run(
        ["agy", "usage", "--json"],
        env=env,
        capture_output=True,
        encoding="utf-8",
        timeout=timeout,
        check=False,
    )
    if result.returncode != 0 or not result.stdout.strip():
        return None
    try:
        return parse_usage_json(result.stdout)
    except KeyError, ValueError:
        return None


def quota_delta(before: QuotaSnapshot, after: QuotaSnapshot) -> dict[str, float]:
    """Compute remaining-fraction consumption per bucket ID."""
    start = before.by_bucket_id()
    end = after.by_bucket_id()
    deltas: dict[str, float] = {}
    for bucket_id, before_bucket in start.items():
        after_bucket = end.get(bucket_id)
        if after_bucket is None or before_bucket.disabled or after_bucket.disabled:
            continue
        delta = before_bucket.remaining_fraction - after_bucket.remaining_fraction
        if delta != 0:
            deltas[bucket_id] = round(delta, 8)
    return deltas
