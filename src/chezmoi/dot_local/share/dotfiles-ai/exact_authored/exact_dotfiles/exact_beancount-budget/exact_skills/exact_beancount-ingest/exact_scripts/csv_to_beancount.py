# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Reference CSV-to-Beancount converter using only the Python standard library."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from collections.abc import Container, Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, unquote, urlsplit

TRANSFER_ACCOUNT = "Assets:Transfers:InTransit"
ATTRIBUTION_WINDOW_DAYS = 3
MARKER_NAME = re.compile(r"[A-Za-z0-9_./-]+")
SECRET_QUERY_KEYS = {
    "token",
    "api_key",
    "access_token",
    "id_token",
    "refresh_token",
    "sig",
    "signature",
    "auth",
    "credential",
    "key",
    "pass",
    "password",
    "secret",
    "x_amz_signature",
    "x_amz_security_token",
    "x_goog_signature",
}
AttributionKey = tuple[int, Decimal, str, bool]
Attribution = dict[str, Any]


@dataclass(frozen=True, slots=True)
class Row:
    date: date
    payee: str
    narration: str
    amount: Decimal
    currency: str = "USD"
    is_transfer: bool = False


def fingerprint(source_account: str, row: Row) -> str:
    payload = f"{source_account}|{row.date}|{row.amount:.2f}|{row.currency}|{row.payee}|{row.narration}"
    return hashlib.sha256(payload.encode()).hexdigest()[:16]


def load_attributions(
    attributions_dir: Path | None,
) -> dict[AttributionKey, list[Attribution]]:
    if attributions_dir is None or not attributions_dir.is_dir():
        return {}
    index: dict[AttributionKey, list[Attribution]] = defaultdict(list)
    for path in sorted(attributions_dir.glob("*.json")):
        data: Attribution = json.loads(path.read_text(encoding="utf-8"))
        amount = Decimal(str(data["amount"]))
        signed = data.get("split_mode") == "signed"
        key = (
            date.fromisoformat(data["date"]).toordinal(),
            amount if signed else abs(amount),
            str(data["currency"]),
            signed,
        )
        index[key].append(data)
    return index


def _candidate_keys(row: Row, days: Iterable[int], available: Container[AttributionKey]) -> list[AttributionKey]:
    return [
        key
        for day in days
        for key in ((day, abs(row.amount), row.currency, False), (day, row.amount, row.currency, True))
        if key in available
    ]


def _match_attributions(rows: list[Row], index: dict[AttributionKey, list[Attribution]]) -> dict[int, Attribution]:
    """Assign each receipt to at most one row, with exact matches taking priority."""
    exact = {
        position: _candidate_keys(row, (row.date.toordinal(),), index.keys())
        for position, row in enumerate(rows)
        if not row.is_transfer
    }
    exact_claims = Counter(key for keys in exact.values() for key in keys)
    matches = {
        position: keys[0]
        for position, keys in exact.items()
        if len(keys) == 1 and exact_claims[keys[0]] == len(index[keys[0]]) == 1
    }
    available = index.keys() - set(matches.values())
    nearby = {}
    for position, keys in exact.items():
        if not keys:
            day = rows[position].date.toordinal()
            days = range(day - ATTRIBUTION_WINDOW_DAYS, day + ATTRIBUTION_WINDOW_DAYS + 1)
            nearby[position] = _candidate_keys(rows[position], days, available)
    # Ambiguous rows still compete for the receipts they could match.
    nearby_claims = Counter(key for keys in nearby.values() for key in keys)
    matches.update(
        (position, keys[0])
        for position, keys in nearby.items()
        if len(keys) == 1 and not exact_claims[keys[0]] and nearby_claims[keys[0]] == len(index[keys[0]]) == 1
    )
    return {position: index[key][0] for position, key in matches.items()}


def _read_rows(csv_path: Path) -> list[Row]:
    with csv_path.open(encoding="utf-8", newline="") as fh:
        rows: list[Row] = []
        for raw in csv.DictReader(fh, skipinitialspace=True):
            r = {k.strip(): v for k, v in raw.items() if k is not None}
            rows.append(
                Row(
                    date=date.fromisoformat(r["date"].strip()),
                    payee=r["payee"].strip(),
                    narration=r["narration"].strip(),
                    amount=Decimal(r["amount"].strip()),
                    currency=r.get("currency", "USD").strip() or "USD",
                    is_transfer=r.get("transfer", "").strip().lower() in {"1", "true", "yes"},
                )
            )
        return rows


def _counter_postings(row: Row, account: str, attr: Attribution) -> list[str]:
    splits = attr.get("splits") or []
    split_mode = attr.get("split_mode", "absolute")
    if split_mode not in ("absolute", "signed") or (split_mode == "signed" and not splits):
        msg = f"Invalid split_mode for {row.date}: use absolute, or signed with splits"
        raise ValueError(msg)
    if not splits:
        return [f"  {account}  {-row.amount:.2f} {row.currency}"]
    amounts = [Decimal(str(split["amount"])) for split in splits]
    if split_mode == "absolute":
        sign = Decimal(-1) if row.amount > 0 else Decimal(1)
        amounts = [sign * abs(amount) for amount in amounts]
    elif any(not amount.is_finite() or amount != round(amount, 2) for amount in amounts):
        msg = f"Signed split amounts must be whole cents for {row.date}"
        raise ValueError(msg)
    if sum(amounts, Decimal("0.00")) != -row.amount:
        msg = f"Split penny-sum mismatch for {row.date} {row.payee}"
        raise ValueError(msg)
    return [f"  {s['account']}  {amt:.2f} {row.currency}" for s, amt in zip(splits, amounts, strict=True)]


def _transaction_markers(attr: Attribution) -> str:
    markers = []
    for field, prefix in (("tags", "#"), ("links", "^")):
        names = attr.get(field, [])
        if not isinstance(names, list) or any(
            not isinstance(name, str) or not MARKER_NAME.fullmatch(name) for name in names
        ):
            msg = f"Invalid {field}: use a list of Beancount names without prefixes"
            raise ValueError(msg)
        markers.extend(f" {prefix}{name}" for name in names)
    return "".join(markers)


def _validate_attribution_url(value: object) -> str:
    message = "Invalid attribution url: use an HTTPS link without credentials, secret parameters, or path traversal"
    if not isinstance(value, str) or any(ord(char) < 33 or char.isspace() or char == "\\" for char in value):
        raise ValueError(message)
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError:
        raise ValueError(message) from None
    path = unquote(parts.path)
    if (
        parts.scheme != "https"
        or parts.hostname is None
        or port == 0
        or parts.username is not None
        or "\\" in path
        or ".." in path.split("/")
        or any(
            key.casefold().replace("-", "_") in SECRET_QUERY_KEYS
            for parameters in (parts.query, parts.fragment, parts.fragment.partition("?")[2])
            for key, _ in parse_qsl(parameters, keep_blank_values=True)
        )
    ):
        raise ValueError(message)
    return value


def convert_csv(
    csv_path: Path,
    source_account: str,
    default_account: str = "Expenses:Uncategorized",
    attributions_dir: Path | None = None,
    expected: tuple[int, Decimal] | None = None,
) -> str:
    rows = _read_rows(csv_path)
    total = sum((r.amount for r in rows), Decimal("0.00"))
    if expected is not None:
        expected_rows, expected_sum = expected
        if len(rows) != expected_rows:
            msg = f"Row count mismatch: got {len(rows)}, expected {expected_rows}"
            raise ValueError(msg)
        if total != expected_sum:
            msg = f"Penny-sum mismatch: got {total:.2f}, expected {expected_sum:.2f}"
            raise ValueError(msg)

    attributions = _match_attributions(rows, load_attributions(attributions_dir))
    source = json.dumps(csv_path.name, ensure_ascii=False)
    blocks: list[str] = []
    emitted_sum = Decimal("0.00")
    for position, row in enumerate(rows):
        attr = attributions.get(position, {})
        account = TRANSFER_ACCOUNT if row.is_transfer else (str(attr["category"]) if attr else default_account)
        narration = row.narration
        note = attr.get("note")
        if isinstance(note, str) and (note := " ".join(note.split())):
            narration = f"{narration} — {note}" if narration else note
        payee_text = json.dumps(row.payee, ensure_ascii=False)
        narration_text = json.dumps(narration, ensure_ascii=False)
        lines = [
            f"{row.date} * {payee_text} {narration_text}{_transaction_markers(attr)}",
            f'  fingerprint: "{fingerprint(source_account, row)}"',
            f"  source: {source}",
        ]
        if attr:
            reference = json.dumps(f"attributions/{attr['id']}.json", ensure_ascii=False)
            lines.append(f"  attribution: {reference}")
            for field in ("receipt", "order_id"):
                value = attr.get(field)
                if isinstance(value, str) and value:
                    lines.append(f"  {field}: {json.dumps(value, ensure_ascii=False)}")
            if (url := attr.get("url")) is not None:
                lines.append(f"  url: {json.dumps(_validate_attribution_url(url), ensure_ascii=False)}")
        lines.append(f"  {source_account}  {row.amount:.2f} {row.currency}")
        lines.extend(_counter_postings(row, account, attr))
        blocks.append("\n".join(lines))
        emitted_sum += row.amount

    if len(blocks) != len(rows) or emitted_sum != total:
        msg = "Internal conservation check failed"
        raise ValueError(msg)
    return "\n\n".join(blocks) + ("\n" if blocks else "")


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="csv-to-beancount",
        description="Convert a CSV statement to Beancount transactions using only the stdlib.",
    )
    parser.add_argument("csv_path", type=Path, help="Path to the input CSV file.")
    parser.add_argument("source_account", help="Beancount account for the statement source.")
    parser.add_argument(
        "--default-account",
        default="Expenses:Uncategorized",
        help="Fallback account when no attribution matches (default: Expenses:Uncategorized).",
    )
    parser.add_argument(
        "--attributions-dir",
        type=Path,
        default=None,
        help="Optional directory containing attributions/*.json files.",
    )
    parser.add_argument(
        "--expected-rows",
        type=int,
        default=None,
        help="Expected number of CSV rows (requires --expected-sum).",
    )
    parser.add_argument(
        "--expected-sum",
        type=Decimal,
        default=None,
        help="Expected penny-sum of the CSV amount column (requires --expected-rows).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    if (args.expected_rows is None) != (args.expected_sum is None):
        sys.stderr.write("--expected-rows and --expected-sum must be provided together\n")
        return 2
    expected = (args.expected_rows, args.expected_sum) if args.expected_rows is not None else None
    output = convert_csv(
        args.csv_path,
        args.source_account,
        default_account=args.default_account,
        attributions_dir=args.attributions_dir,
        expected=expected,
    )
    sys.stdout.write(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
