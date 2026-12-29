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
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

TRANSFER_ACCOUNT = "Assets:Transfers:InTransit"
ATTRIBUTION_WINDOW_DAYS = 3
AttributionKey = tuple[int, Decimal, str]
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
        key = (
            date.fromisoformat(data["date"]).toordinal(),
            abs(Decimal(str(data["amount"]))),
            str(data["currency"]),
        )
        index[key].append(data)
    return index


def _match_attributions(rows: list[Row], index: dict[AttributionKey, list[Attribution]]) -> dict[int, Attribution]:
    """Assign each receipt to at most one row, with exact matches taking priority."""
    row_keys = {
        position: (row.date.toordinal(), abs(row.amount), row.currency)
        for position, row in enumerate(rows)
        if not row.is_transfer
    }
    claims = Counter(row_keys.values())
    exact_keys = claims.keys() & index.keys()
    exact_matches = {key for key in exact_keys if claims[key] == len(index[key]) == 1}
    available_keys = index.keys() - exact_matches
    matches: dict[int, AttributionKey] = {}
    for position, row_key in row_keys.items():
        if row_key in exact_keys:
            key = row_key
        else:
            day, amount, currency = row_key
            nearby = [
                candidate
                for offset in range(-ATTRIBUTION_WINDOW_DAYS, ATTRIBUTION_WINDOW_DAYS + 1)
                if (candidate := (day + offset, amount, currency)) in available_keys
            ]
            # An ambiguous row can still compete with another row for a receipt.
            claims.update(candidate for candidate in nearby if candidate not in exact_keys)
            if len(nearby) != 1 or nearby[0] in exact_keys:
                continue
            key = nearby[0]
        if len(index[key]) == 1:
            matches[position] = key

    return {position: index[key][0] for position, key in matches.items() if claims[key] == 1}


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


def _counter_postings(row: Row, account: str, splits: list[dict[str, Any]]) -> list[str]:
    if not splits:
        return [f"  {account}  {-row.amount:.2f} {row.currency}"]
    sign = Decimal(-1) if row.amount > 0 else Decimal(1)
    amounts = [sign * abs(Decimal(str(s["amount"]))) for s in splits]
    if sum(amounts, Decimal("0.00")) != -row.amount:
        msg = f"Split penny-sum mismatch for {row.date} {row.payee}"
        raise ValueError(msg)
    return [f"  {s['account']}  {amt:.2f} {row.currency}" for s, amt in zip(splits, amounts, strict=True)]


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
        attr = attributions.get(position)
        account = (
            TRANSFER_ACCOUNT if row.is_transfer else (str(attr["category"]) if attr is not None else default_account)
        )
        splits = list(attr.get("splits") or []) if attr is not None else []
        payee, narration = (
            row.payee.replace('"', '\\"'),
            row.narration.replace('"', '\\"'),
        )
        lines = [
            f'{row.date} * "{payee}" "{narration}"',
            f'  fingerprint: "{fingerprint(source_account, row)}"',
            f"  source: {source}",
        ]
        if attr is not None:
            reference = json.dumps(f"attributions/{attr['id']}.json", ensure_ascii=False)
            lines.append(f"  attribution: {reference}")
            for field in ("receipt", "order_id"):
                value = attr.get(field)
                if isinstance(value, str) and value:
                    lines.append(f"  {field}: {json.dumps(value, ensure_ascii=False)}")
        lines.append(f"  {source_account}  {row.amount:.2f} {row.currency}")
        lines.extend(_counter_postings(row, account, splits))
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
