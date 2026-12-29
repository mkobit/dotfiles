"""Reference CSV-to-Beancount converter using only the Python standard library."""

from __future__ import annotations

import csv
import hashlib
import json
from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from pathlib import Path

TRANSFER_ACCOUNT = "Assets:Transfers:InTransit"


@dataclass(frozen=True, slots=True)
class Row:
    date: str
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
) -> dict[tuple[str, Decimal, str], dict[str, Any]]:
    if attributions_dir is None or not attributions_dir.is_dir():
        return {}
    index: dict[tuple[str, Decimal, str], dict[str, Any]] = {}
    for path in sorted(attributions_dir.glob("*.json")):
        data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        key = (
            str(data["date"]),
            abs(Decimal(str(data["amount"]))),
            str(data["currency"]),
        )
        index[key] = data
    return index


def _read_rows(csv_path: Path) -> list[Row]:
    with csv_path.open(encoding="utf-8", newline="") as fh:
        rows: list[Row] = []
        for raw in csv.DictReader(fh, skipinitialspace=True):
            r = {k.strip(): v for k, v in raw.items() if k is not None}
            rows.append(
                Row(
                    date=r["date"].strip(),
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

    attrs = load_attributions(attributions_dir)
    blocks: list[str] = []
    emitted_sum = Decimal("0.00")
    for row in rows:
        attr = None if row.is_transfer else attrs.get((row.date, abs(row.amount), row.currency))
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
        ]
        if attr is not None:
            lines.append(f'  attribution: "attributions/{attr["id"]}.json"')
        lines.append(f"  {source_account}  {row.amount:.2f} {row.currency}")
        lines.extend(_counter_postings(row, account, splits))
        blocks.append("\n".join(lines))
        emitted_sum += row.amount

    if len(blocks) != len(rows) or emitted_sum != total:
        msg = "Internal conservation check failed"
        raise ValueError(msg)
    return "\n\n".join(blocks) + ("\n" if blocks else "")
