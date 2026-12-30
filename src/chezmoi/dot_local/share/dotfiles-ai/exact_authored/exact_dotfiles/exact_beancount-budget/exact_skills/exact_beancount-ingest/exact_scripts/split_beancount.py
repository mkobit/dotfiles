# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Deterministic, conservation-checked Beancount file splitter (by month or quarter).

Splits a large single-account annual `.beancount` file into cohesive monthly
(or quarterly) files that one glob `include` can load, enforcing:
  1. Exact transaction count conservation
  2. Exact `fingerprint:` multiset conservation
  3. Exact per-(account, currency) Decimal posting-sum conservation

Usage:
  uv run split_beancount.py <input.beancount> --out-dir <dir> --slug <slug> [--granularity month|quarter] [--dry-run] [--force]

Stops without writing if an output file exists, unless `--force` is set.
"""

from __future__ import annotations

import argparse
import re
import sys
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

TXN_HEADER_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})\s+([*!])\s+")
FINGERPRINT_RE = re.compile(r'^\s+fingerprint:\s+"([^"]+)"\s*$')
POSTING_RE = re.compile(r"^\s+([A-Z][A-Za-z0-9:-]+)\s+(-?\d+(?:\.\d+)?)\s+([A-Z][A-Z0-9._-]*)\b")


def parse_blocks(text: str) -> tuple[list[str], list[tuple[str, str]]]:
    """Parse header comments and (date_str, block_text) tuples."""
    lines = text.splitlines(keepends=True)
    header: list[str] = []
    blocks: list[tuple[str, str]] = []
    cur_date: str | None = None
    cur_lines: list[str] = []

    for line in lines:
        m = TXN_HEADER_RE.match(line)
        if m:
            if cur_date is not None:
                blocks.append((cur_date, "".join(cur_lines).rstrip() + "\n"))
            cur_date = f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
            cur_lines = [line]
        elif cur_date is None:
            header.append(line)
        else:
            cur_lines.append(line)

    if cur_date is not None:
        blocks.append((cur_date, "".join(cur_lines).rstrip() + "\n"))

    return header, blocks


def summarize_blocks(
    blocks: list[tuple[str, str]],
) -> tuple[int, Counter[str], dict[tuple[str, str], Decimal]]:
    """Compute exact txn count, fingerprint multiset, and posting sums."""
    fps: Counter[str] = Counter()
    sums: dict[tuple[str, str], Decimal] = defaultdict(Decimal)

    for _, blk in blocks:
        for line in blk.splitlines():
            m_fp = FINGERPRINT_RE.match(line)
            if m_fp:
                fps[m_fp.group(1)] += 1
                continue
            m_p = POSTING_RE.match(line)
            if m_p:
                acct, amt, curr = m_p.group(1), Decimal(m_p.group(2)), m_p.group(3)
                sums[(acct, curr)] += amt

    return len(blocks), fps, dict(sums)


def bucket_key(date_str: str, granularity: str) -> str:
    year, month, _ = date_str.split("-")
    if granularity == "month":
        return f"{year}-{month}"
    if granularity == "quarter":
        q = (int(month) - 1) // 3 + 1
        return f"{year}-Q{q}"
    raise ValueError(f"Unsupported granularity: {granularity}")


def main() -> int:
    ap = argparse.ArgumentParser(description="Deterministically split a Beancount file.")
    ap.add_argument("input_file", type=Path, help="Source .beancount file")
    ap.add_argument("--out-dir", type=Path, required=True, help="Output directory for split files")
    ap.add_argument("--slug", type=str, required=True, help="Filename slug (e.g. example-visa)")
    ap.add_argument("--granularity", choices=["month", "quarter"], default="month")
    ap.add_argument("--dry-run", action="store_true", help="Verify split plan without writing files")
    ap.add_argument("--force", action="store_true", help="Overwrite existing output files")
    args = ap.parse_args()

    raw = args.input_file.read_text(encoding="utf-8")
    header, blocks = parse_blocks(raw)
    dropped = [line.rstrip() for line in header if line.strip() and not line.lstrip().startswith((";", "*", "#"))]
    if dropped:
        raise SystemExit(f"ERROR: {args.input_file} has content before the first transaction: {dropped[0]}")
    if not blocks:
        raise SystemExit(f"ERROR: No transactions found in {args.input_file}")

    orig_count, orig_fps, orig_sums = summarize_blocks(blocks)

    buckets: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for dt, blk in blocks:
        buckets[bucket_key(dt, args.granularity)].append((dt, blk))

    # Re-verify conservation across buckets before writing anything
    split_blocks = [item for key in sorted(buckets) for item in buckets[key]]
    split_count, split_fps, split_sums = summarize_blocks(split_blocks)

    assert split_count == orig_count, f"Txn count mismatch: {split_count} != {orig_count}"
    assert split_fps == orig_fps, "Fingerprint multiset mismatch!"
    assert split_sums == orig_sums, "Posting penny-sum mismatch!"

    names = {key: f"{key}-{args.slug}.beancount" for key in sorted(buckets)}
    existing = [name for name in names.values() if (args.out_dir / name).exists()]
    if existing and not args.force:
        raise SystemExit(f"ERROR: {args.out_dir} already has {', '.join(existing)}. Use --force to overwrite.")

    print(
        f"[OK] {args.input_file.name}: {orig_count} txns -> {len(buckets)} {args.granularity} files "
        f"(fps={sum(orig_fps.values())}, accounts_checked={len(orig_sums)})"
    )

    if not args.dry_run:
        args.out_dir.mkdir(parents=True, exist_ok=True)

    for key, fname in names.items():
        items = buckets[key]
        content = f";; {args.slug} — {key} ({len(items)} transactions)\n\n" + "\n".join(blk for _, blk in items)
        line_count = content.count("\n")
        print(f"  {fname:45s} | {len(items):4d} txns | {line_count:4d} lines")
        if not args.dry_run:
            (args.out_dir / fname).write_text(content, encoding="utf-8")

    return 0


if __name__ == "__main__":
    sys.exit(main())
