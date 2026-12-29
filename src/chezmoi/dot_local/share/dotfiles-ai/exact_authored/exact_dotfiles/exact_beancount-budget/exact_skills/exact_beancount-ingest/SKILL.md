---
name: beancount-ingest
description: Generate, validate, and ingest direct Beancount transactions from CSV exports, receipts, and attribution files using zero-PII external ledger conventions. Use when converting statements, adding Beancount entries, modeling investments, or checking ledger integrity in Gemini Web or locally.
---

# Beancount ingest

Generate `.beancount` entries directly (v0) without intermediate YAML compilers or SQLite exports.
Keep all real ledger files, statements, receipts, CSV exports, and `attributions/*.json` files in an external ledger root (for example, Google Drive). Never commit `.beancount`, `.csv`, `.ofx`, `.qfx`, or `.pdf` files to git, and never add `pymupdf` or `onnxruntime`.

## Environment bootstrap

- **Gemini Web (Python 3.11.2 sandbox)**: Install the binary wheel directly:

  ```sh
  pip install --only-binary=:all: beancount
  ```

  Add `beanquery` only when running queries.
- **Local (`uv` / `uvx` available)**: Run tools without modifying repository dependencies:

  ```sh
  # Zero-install Beancount and Beanquery commands
  uvx --from beancount bean-check /tmp/check.beancount
  uvx --from beanquery bean-query /path/to/ledger/main.beancount "SELECT date, payee, narration LIMIT 5"

  # PEP 723 cross-file validator (isolated cache with only beancount)
  uv run --script scripts/ledger_check.py /path/to/ledger/main.beancount
  uvx --with beancount python scripts/ledger_check.py /path/to/ledger/main.beancount

  # Stdlib-only CSV converter
  python3 scripts/csv_to_beancount.py statement.csv Assets:Checking --attributions-dir attributions
  uv run --no-project scripts/csv_to_beancount.py statement.csv Assets:Checking --attributions-dir attributions
  ```

## Drive-only ledger layout

Keep these files in the external ledger root (see [references/starter-ledger.md](references/starter-ledger.md) for templates and the attribution schema):

- `main.beancount` — options plus `include` directives (`accounts.beancount`, `balances.beancount`, optional `investments.beancount`, and files under `imports/`).
- `accounts.beancount` — commodity declarations and `open` directives.
- `balances.beancount` — opening balances and balance assertions (survives clean rebuilds).
- `attributions/<id>.json` — pre-captured merchant, category, or split metadata.
- `imports/` — new monthly or account `.beancount` files.
- `receipts/` — optional PDFs or images.

For brokerage accounts, lots, dividends, and capital gains, see [references/investments.md](references/investments.md).

## Accounts, metadata, tags, and links

- Keep the chart of accounts focused on broad functional categories (for example, `Expenses:Food:Groceries`, `Expenses:Food:Dining`). Store merchant identity in `payee` and `narration`, not in account names.
- Use `#tags` and `^links` for granular classifications.
- Attach these metadata keys to imported transactions:
  - `source:` — provenance path or URL. Reject embedded credentials, `..` path traversal, and secret query parameters (`token`, `api_key`, `access_token`, `sig`, `signature`, `auth`, `credential`, `key`, `pass`, `password`, `secret`).
  - `receipt:` — relative path to a receipt file in the external ledger root.
  - `order_id:` — merchant order or invoice identifier.
  - `fingerprint:` — deterministic 16-hex-character SHA-256 prefix over `source_account|date|amount:.2f|currency|payee|narration` to detect cross-file duplicates without suppressing legitimate same-value transactions.
  - `attribution:` — `"attributions/<id>.json"`.

## Validation gate and Drive write rules

- **Append-by-new-file rule**: Write each new import as a new `.beancount` file under `imports/`. Never mutate historical `.beancount` files in place.
- **Mandatory 2-line temp-include `bean-check` gate**: Before publishing a newly generated file, validate it with a temporary wrapper that includes `accounts.beancount` and the new file:

  ```beancount
  include "accounts.beancount"
  include "imports/2026-01-checking.beancount"
  ```

  Run `bean-check /tmp/check.beancount` (or `uvx --from beancount bean-check /tmp/check.beancount`) with matching paths and fix all errors before saving to Drive.
- **Cross-file integrity checks**: Run [scripts/ledger_check.py](scripts/ledger_check.py) locally via `uv run --script scripts/ledger_check.py /path/to/ledger/main.beancount` or `uvx --with beancount python scripts/ledger_check.py /path/to/ledger/main.beancount` to check:
  - Full `beancount.loader.load_file` errors.
  - Non-zero or >14-day-aged `Assets:Transfers:InTransit` balances.
  - Cross-file duplicate `fingerprint:` values.
  - Unlinked `attributions/*.json` files older than 30 days.

## Transfer clearing

Route transfers between owned accounts through `Assets:Transfers:InTransit` so each leg can be imported independently and reconcile to `0.00 USD`.

## CSV conversion invariants

Use [scripts/csv_to_beancount.py](scripts/csv_to_beancount.py) as the stdlib-only (`csv`, `hashlib`, `json`, `dataclasses`, `Decimal`) reference converter (`python3 scripts/csv_to_beancount.py ...` or `uv run --no-project scripts/csv_to_beancount.py ...`). Enforce:

- **Exact row-count conservation**: `len(rows) == expected_rows` and `len(blocks) == len(rows)`.
- **Exact penny-sum conservation**: `sum(amounts) == expected_sum` and split penny-sum equals `-row.amount`.
- **Header whitespace handling**: Use `skipinitialspace=True` and `.strip()` on header keys and cell values (bank CSVs often put spaces after commas).
- **Fail loud**: Raise on missing or unparseable dates, amounts, or unrecognized actions. Never silently skip rows or default missing numeric fields to `0`.

## Real-world gotchas and safety rules

- **Rule ordering**: Evaluate specific and threshold rules before generic substring rules so first-match-wins does not shadow narrower rules (for example, a large-fare rule before generic merchant substring matching).
- **Sign conventions**: Card `Sale` exports can carry negative amounts. Compare with `abs(amount)` instead of `amount > threshold`.
- **Itemized splits and tax allocation**: Split coarse totals across functional accounts including allocated tax. Verify per-currency zero balance. Cross-check paystub net deposits against checking imports and mortgage principal/interest/escrow against cash outflows to avoid double counting.
- **Duplicate PDF labels**: Paystub pages can repeat a label (for example, earnings lines). Suffix duplicate keys with an index so metadata is not collapsed.
- **Opening balances**: Keep opening balances and manual adjustments in `balances.beancount`, never hard-coded in scripts.
- **Never invent missing fields**: Do not fabricate dates, amounts, currencies, tax splits, payees, or accounts. Stop and ask on missing, ambiguous, or undeclared values.
- **Require operator approval**: Ask before applying categorization or override edits.
