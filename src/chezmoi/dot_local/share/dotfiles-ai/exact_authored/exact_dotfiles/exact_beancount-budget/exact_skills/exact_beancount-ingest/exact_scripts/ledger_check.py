# /// script
# requires-python = ">=3.11"
# dependencies = [
#   "beancount>=3.2.3",
# ]
# ///
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

from beancount.core import data
from beancount.loader import load_file

IN_TRANSIT_ACCOUNT = "Assets:Transfers:InTransit"
IN_TRANSIT_MAX_DAYS = 14
ATTRIBUTION_MAX_DAYS = 30


def _attribution_date(path: Path) -> date:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        raw_date = payload.get("date")
        if isinstance(raw_date, str):
            return date.fromisoformat(raw_date)
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        pass
    return datetime.fromtimestamp(path.stat().st_mtime, tz=UTC).date()


def _check_in_transit(entries: list[data.Directive], as_of: date) -> list[str]:
    balances: defaultdict[str, Decimal] = defaultdict(Decimal)
    earliest: dict[str, date] = {}
    for entry in entries:
        if not isinstance(entry, data.Transaction):
            continue
        for posting in entry.postings:
            if posting.account != IN_TRANSIT_ACCOUNT or posting.units is None:
                continue
            number = posting.units.number
            currency = posting.units.currency
            if number is None:
                continue
            balances[currency] += number
            prev = earliest.get(currency)
            if prev is None or entry.date < prev:
                earliest[currency] = entry.date

    issues: list[str] = []
    for currency, total in sorted(balances.items()):
        if total == 0:
            continue
        oldest = earliest[currency]
        age_days = (as_of - oldest).days
        if age_days > IN_TRANSIT_MAX_DAYS:
            issues.append(
                f"{IN_TRANSIT_ACCOUNT}: non-zero aged balance {total} {currency} "
                f"(oldest posting {oldest.isoformat()}, {age_days} days old)"
            )
        else:
            issues.append(
                f"{IN_TRANSIT_ACCOUNT}: non-zero balance {total} {currency} "
                f"(oldest posting {oldest.isoformat()}, {age_days} days old)"
            )
    return issues


def _check_duplicate_fingerprints(entries: list[data.Directive]) -> list[str]:
    seen: defaultdict[str, list[tuple[str, int]]] = defaultdict(list)
    for entry in entries:
        if not isinstance(entry, data.Transaction):
            continue
        fp = entry.meta.get("fingerprint")
        if isinstance(fp, str) and fp:
            filename = str(entry.meta.get("filename", "<unknown>"))
            lineno = int(entry.meta.get("lineno", 0))
            seen[fp].append((filename, lineno))

    issues: list[str] = []
    for fp, locations in sorted(seen.items()):
        if len({loc[0] for loc in locations}) > 1:
            formatted = ", ".join(f"{name}:{line}" for name, line in locations)
            issues.append(f"duplicate fingerprint {fp!r} across files: {formatted}")
    return issues


def _check_unlinked_attributions(
    entries: list[data.Directive],
    ledger_dir: Path,
    as_of: date,
) -> list[str]:
    attributions_dir = ledger_dir / "attributions"
    if not attributions_dir.is_dir():
        return []

    linked: set[str] = set()
    for entry in entries:
        if not isinstance(entry, data.Transaction):
            continue
        ref = entry.meta.get("attribution")
        if isinstance(ref, str) and ref.strip():
            linked.add(Path(ref.strip()).stem)

    issues: list[str] = []
    for path in sorted(attributions_dir.glob("*.json")):
        if path.stem in linked:
            continue
        attr_date = _attribution_date(path)
        age_days = (as_of - attr_date).days
        if age_days > ATTRIBUTION_MAX_DAYS:
            issues.append(f"unlinked attribution {path.name} (dated {attr_date.isoformat()}, {age_days} days old)")
    return issues


def check_ledger(ledger_path: Path, *, as_of: date | None = None) -> list[str]:
    """Validate a Beancount ledger and return human-readable issue strings."""
    check_date = as_of if as_of is not None else datetime.now(tz=UTC).date()
    entries, errors, _options = load_file(str(ledger_path))

    issues = [
        f"beancount: {err.source.get('filename', '<unknown>')}:{err.source.get('lineno', 0)}: {err.message}"
        for err in errors
    ]
    issues.extend(_check_in_transit(entries, check_date))
    issues.extend(_check_duplicate_fingerprints(entries))
    issues.extend(_check_unlinked_attributions(entries, ledger_path.parent, check_date))
    return issues


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="ledger-check",
        description="Validate a Beancount ledger and attribution links.",
    )
    parser.add_argument(
        "ledger",
        type=Path,
        help="Path to the root Beancount ledger file (e.g. main.beancount).",
    )
    parser.add_argument(
        "--as-of",
        type=date.fromisoformat,
        default=None,
        help="Reference date for age checks (YYYY-MM-DD, defaults to today UTC).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    issues = check_ledger(args.ledger, as_of=args.as_of)
    for issue in issues:
        sys.stderr.write(f"{issue}\n")
    return 1 if issues else 0


if __name__ == "__main__":
    raise SystemExit(main())
