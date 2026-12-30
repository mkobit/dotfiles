"""Validate the beancount-ingest skill, references, and scripts."""

import importlib.util
import json
import py_compile
import re
import subprocess
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from beancount.core.data import Transaction
from beancount.loader import load_file
from test_ai_content_apply import ROOT, Machine

REPO_ROOT = Path(__file__).resolve().parents[3]
PLUGIN_TOML = REPO_ROOT / "src/chezmoi/.chezmoidata/ai/authored_plugins/dotfiles/beancount-budget.toml"
SKILL_DIR = (
    REPO_ROOT
    / "src/chezmoi/dot_local/share/dotfiles-ai/exact_authored/exact_dotfiles"
    / "exact_beancount-budget/exact_skills/exact_beancount-ingest"
)
CSV_SCRIPT = SKILL_DIR / "exact_scripts/csv_to_beancount.py"
LEDGER_CHECK_SCRIPT = SKILL_DIR / "exact_scripts/ledger_check.py"
SPLIT_SCRIPT = SKILL_DIR / "exact_scripts/split_beancount.py"

ACCOUNTS_BEANCOUNT = """\
option "operating_currency" "USD"
2025-01-01 open Assets:Checking USD
2025-01-01 open Assets:Savings USD
2025-01-01 open Assets:Transfers:InTransit USD
2025-01-01 open Expenses:Food:Groceries USD
2025-01-01 open Expenses:Shopping USD
2025-01-01 open Expenses:Uncategorized USD
2025-01-01 open Income:Sales USD
2025-01-01 open Expenses:Fees USD
2025-01-01 open Expenses:Shipping USD
"""


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # Register in sys.modules before exec so @dataclass(slots=True) can resolve string annotations.
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop(spec.name, None)
    return module


def _load_csv_module():
    return _load_module("csv_to_beancount", CSV_SCRIPT)


def _load_ledger_check_module():
    return _load_module("ledger_check", LEDGER_CHECK_SCRIPT)


def test_plugin_and_skill_files_exist():
    assert PLUGIN_TOML.is_file()
    plugin_text = PLUGIN_TOML.read_text(encoding="utf-8")
    assert "[ai.authored_plugins.dotfiles.beancount-budget]" in plugin_text
    assert "hosts = []" in plugin_text

    expected = [
        SKILL_DIR / "SKILL.md",
        SKILL_DIR / "exact_agents/openai.yaml",
        SKILL_DIR / "exact_references/starter-ledger.md",
        SKILL_DIR / "exact_references/investments.md",
        CSV_SCRIPT,
        LEDGER_CHECK_SCRIPT,
        SPLIT_SCRIPT,
    ]
    for path in expected:
        assert path.is_file(), f"Missing {path}"

    openai_yaml = (SKILL_DIR / "exact_agents/openai.yaml").read_text(encoding="utf-8")
    assert 'display_name: "Beancount ingest"' in openai_yaml


def test_skill_documents_unified_uv_route():
    content = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
    assert "pip install --only-binary=:all: uv" in content
    assert "uvx --from beancount bean-check" in content
    assert "uv run scripts/ledger_check.py" in content
    assert "uv run scripts/csv_to_beancount.py" in content
    assert "uv run scripts/split_beancount.py" in content
    assert "uvx --from beanquery bean-query" in content
    assert "pip install --only-binary=:all: beancount" not in content
    assert "uvx --with beancount python" not in content
    assert "uv run --no-project" not in content


def test_csv_to_beancount_has_pep723_header_and_valid_beancount_output(tmp_path):
    source = CSV_SCRIPT.read_text(encoding="utf-8")
    assert source.startswith("# /// script\n")
    assert 'requires-python = ">=3.11"' in source
    assert "dependencies = []" in source

    mod = _load_csv_module()

    csv_path = tmp_path / "statement.csv"
    csv_path.write_text(
        "date, payee, narration, amount, currency, transfer\n"
        "2026-01-15, Example Grocer, Weekly order, -42.50, USD, false\n"
        "2026-01-16, Example Bank, Transfer to savings, -200.00, USD, true\n",
        encoding="utf-8",
    )

    attrs_dir = tmp_path / "attributions"
    attrs_dir.mkdir()
    (attrs_dir / "example.json").write_text(
        json.dumps(
            {
                "id": "example",
                "date": "2026-01-15",
                "amount": "42.50",
                "currency": "USD",
                "merchant": "Example Grocer",
                "category": "Expenses:Food:Groceries",
                "note": 'Household items and "produce"\nfor the week',
                "tags": ["groceries", "home.weekly"],
                "links": ["order-example-1"],
                "receipt": 'receipts/order "copy"\\scan.pdf',
                "order_id": 'order "42"\\A',
                "url": "https://example.test/mail/?view=order#inbox/example",
                "splits": [
                    {"account": "Expenses:Food:Groceries", "amount": "32.50"},
                    {"account": "Expenses:Shopping", "amount": "10.00"},
                ],
            }
        ),
        encoding="utf-8",
    )

    first = mod.convert_csv(
        csv_path,
        source_account="Assets:Checking",
        attributions_dir=attrs_dir,
        expected=(2, Decimal("-242.50")),
    )
    second = mod.convert_csv(
        csv_path,
        source_account="Assets:Checking",
        attributions_dir=attrs_dir,
        expected=(2, Decimal("-242.50")),
    )

    assert first == second
    assert 'attribution: "attributions/example.json"' in first
    assert "Expenses:Food:Groceries  32.50 USD" in first
    assert "Expenses:Shopping  10.00 USD" in first
    assert "Assets:Transfers:InTransit  200.00 USD" in first
    assert len(re.findall(r'fingerprint: "[0-9a-f]{16}"', first)) == 2

    ledger_path = tmp_path / "check.beancount"
    ledger_path.write_text(ACCOUNTS_BEANCOUNT + "\n" + first, encoding="utf-8")
    entries, errors, _options = load_file(str(ledger_path))
    assert errors == []
    purchase, transfer = [entry for entry in entries if isinstance(entry, Transaction)]
    assert purchase.meta["receipt"] == 'receipts/order "copy"\\scan.pdf'
    assert purchase.meta["order_id"] == 'order "42"\\A'
    assert purchase.meta["source"] == "statement.csv"
    assert purchase.meta["url"] == "https://example.test/mail/?view=order#inbox/example"
    assert purchase.tags == {"groceries", "home.weekly"}
    assert purchase.links == {"order-example-1"}
    assert purchase.narration == 'Weekly order — Household items and "produce" for the week'
    without_attribution = mod.convert_csv(csv_path, source_account="Assets:Checking")
    assert re.findall(r'fingerprint: "[0-9a-f]{16}"', first) == re.findall(
        r'fingerprint: "[0-9a-f]{16}"', without_attribution
    )
    assert transfer.meta["source"] == "statement.csv"
    assert "receipt" not in transfer.meta
    assert "order_id" not in transfer.meta


def _write_payout(tmp_path, **details):
    statement = tmp_path / "statement.csv"
    statement.write_text(
        "date,payee,narration,amount,currency\n2026-01-15,Example Marketplace,Net payout,95.00,USD\n",
        encoding="utf-8",
    )
    attrs_dir = tmp_path / "attributions"
    attrs_dir.mkdir()
    (attrs_dir / "payout.json").write_text(
        json.dumps(
            {
                "id": "payout",
                "date": "2026-01-15",
                "amount": "95.00",
                "currency": "USD",
                "merchant": "Example Marketplace",
                "category": "Income:Sales",
                **details,
            }
        ),
        encoding="utf-8",
    )
    return statement, attrs_dir


@pytest.mark.parametrize(
    ("details", "expected_postings"),
    [
        pytest.param(
            {
                "split_mode": "signed",
                "splits": [
                    {"account": "Income:Sales", "amount": "-120.00"},
                    {"account": "Expenses:Fees", "amount": "15.00"},
                    {"account": "Expenses:Shipping", "amount": "10.00"},
                ],
            },
            [("Income:Sales", "-120.00"), ("Expenses:Fees", "15.00"), ("Expenses:Shipping", "10.00")],
            id="signed-net-payout",
        ),
        pytest.param(
            {"splits": [{"account": "Income:Sales", "amount": "95.00"}]},
            [("Income:Sales", "-95.00")],
            id="legacy-credit-positive-split",
        ),
        pytest.param(
            {"splits": [{"account": "Income:Sales", "amount": "-95.00"}]},
            [("Income:Sales", "-95.00")],
            id="legacy-credit-negative-split",
        ),
    ],
)
def test_csv_payout_postings_balance(tmp_path, details, expected_postings):
    statement, attrs_dir = _write_payout(tmp_path, **details)
    result = subprocess.run(
        [
            sys.executable,
            str(CSV_SCRIPT),
            str(statement),
            "Assets:Checking",
            "--attributions-dir",
            str(attrs_dir),
            "--expected-rows",
            "1",
            "--expected-sum",
            "95.00",
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=15,
    )
    assert result.returncode == 0, result.stderr
    ledger = tmp_path / "check.beancount"
    ledger.write_text(ACCOUNTS_BEANCOUNT + "\n" + result.stdout, encoding="utf-8")
    entries, errors, _ = load_file(str(ledger))
    assert errors == []
    (transaction,) = [entry for entry in entries if isinstance(entry, Transaction)]
    assert [(posting.account, posting.units.number, posting.units.currency) for posting in transaction.postings] == [
        ("Assets:Checking", Decimal("95.00"), "USD"),
        *((account, Decimal(amount), "USD") for account, amount in expected_postings),
    ]


def test_csv_signed_attribution_only_matches_rows_with_same_sign(tmp_path):
    statement, attrs_dir = _write_payout(
        tmp_path, split_mode="signed", splits=[{"account": "Income:Sales", "amount": "-95.00"}]
    )
    statement.write_text(
        "date,payee,narration,amount,currency\n"
        "2026-01-15,Example Retailer,Purchase,-95.00,USD\n"
        "2026-01-16,Example Marketplace,Net payout,95.00,USD\n",
        encoding="utf-8",
    )
    mod = _load_csv_module()
    output = mod.convert_csv(statement, "Assets:Checking", attributions_dir=attrs_dir)
    ledger = tmp_path / "check.beancount"
    ledger.write_text(ACCOUNTS_BEANCOUNT + "\n" + output, encoding="utf-8")
    entries, errors, _ = load_file(str(ledger))
    assert errors == []
    purchase, payout = [entry for entry in entries if isinstance(entry, Transaction)]
    assert "attribution" not in purchase.meta
    assert payout.meta["attribution"] == "attributions/payout.json"


@pytest.mark.parametrize(
    ("details", "error"),
    [
        pytest.param(
            {"split_mode": "signed", "splits": [{"account": "Income:Sales", "amount": "-94.99"}]},
            "Split penny-sum mismatch",
            id="signed-splits-off-by-one-cent",
        ),
        pytest.param(
            {
                "split_mode": "signed",
                "splits": [
                    {"account": "Income:Sales", "amount": "-100.005"},
                    {"account": "Expenses:Fees", "amount": "5.005"},
                ],
            },
            "Signed split amounts must be whole cents",
            id="signed-splits-with-fractional-cents",
        ),
        pytest.param({"tags": ["two words"]}, "Invalid tags", id="invalid-tag"),
        pytest.param({"links": "^already-prefixed"}, "Invalid links", id="invalid-link"),
        pytest.param({"url": "javascript:example"}, "Invalid attribution url", id="non-https-url"),
        pytest.param({"url": "https://example-user@example.test"}, "Invalid attribution url", id="url-userinfo"),
        pytest.param({"url": "https://example.test/?%54oken=example"}, "Invalid attribution url", id="url-token"),
        pytest.param(
            {"url": "https://example.test/#access_token=example"}, "Invalid attribution url", id="url-fragment"
        ),
        pytest.param(
            {"url": "https://example.test/#access_token=example&return_to=/order?view=example"},
            "Invalid attribution url",
            id="url-fragment-with-query-delimiter",
        ),
        pytest.param(
            {"url": "https://example.test/?X-Goog-Signature=example"},
            "Invalid attribution url",
            id="signed-cloud-url",
        ),
        pytest.param({"url": "https://example.test:bad/order"}, "Invalid attribution url", id="url-port"),
        pytest.param({"url": "https://example.test/%2e%2e/order"}, "Invalid attribution url", id="url-traversal"),
    ],
)
def test_csv_rejects_invalid_attribution_details(tmp_path, details, error):
    statement, attrs_dir = _write_payout(tmp_path, **details)
    mod = _load_csv_module()
    with pytest.raises(ValueError, match=error) as failure:
        mod.convert_csv(statement, "Assets:Checking", attributions_dir=attrs_dir)
    if "url" in details:
        assert details["url"] not in str(failure.value)


@pytest.mark.parametrize(
    ("bank_rows", "receipt_dates", "expected_matches"),
    [
        pytest.param(
            ["2026-01-15,false"],
            ["2026-01-14", "2026-01-15", "2026-01-16"],
            ["attributions/receipt-2.json"],
            id="one-exact-with-nearby-receipts",
        ),
        pytest.param(
            ["2026-01-15,false"],
            ["2026-01-12"],
            ["attributions/receipt-1.json"],
            id="three-days-before",
        ),
        pytest.param(
            ["2026-01-15,false"],
            ["2026-01-18"],
            ["attributions/receipt-1.json"],
            id="three-days-after",
        ),
        pytest.param(["2026-01-15,false"], ["2026-01-19"], [None], id="outside-three-days"),
        pytest.param(
            ["2026-01-15,false"],
            ["2026-01-15", "2026-01-15"],
            [None],
            id="duplicate-exact-receipts",
        ),
        pytest.param(
            ["2026-01-15,false"],
            ["2026-01-14", "2026-01-17"],
            [None],
            id="multiple-nearby-receipts",
        ),
        pytest.param(
            ["2026-01-15,false", "2026-01-15,false"],
            ["2026-01-15"],
            [None, None],
            id="two-exact-claims",
        ),
        pytest.param(
            ["2026-01-14,false", "2026-01-17,false"],
            ["2026-01-15"],
            [None, None],
            id="two-nearby-claims",
        ),
        pytest.param(
            ["2026-01-15,false", "2026-01-19,false"],
            ["2026-01-13", "2026-01-17"],
            [None, None],
            id="ambiguous-row-still-competes-for-receipt",
        ),
        pytest.param(
            ["2026-01-14,false", "2026-01-15,false"],
            ["2026-01-15"],
            [None, "attributions/receipt-1.json"],
            id="exact-claim-takes-priority",
        ),
        pytest.param(
            ["2026-01-01,false", "2026-01-03,false"],
            ["2026-01-01", "2026-01-05"],
            ["attributions/receipt-1.json", "attributions/receipt-2.json"],
            id="fallback-uses-other-receipt-after-exact-claim",
        ),
        pytest.param(
            ["2026-01-01,false", "2026-01-03,false"],
            ["2026-01-01", "2026-01-01", "2026-01-05"],
            [None, None],
            id="unresolved-exact-receipts-leave-fallback-ambiguous",
        ),
        pytest.param(
            ["2026-01-14,true", "2026-01-15,false"],
            ["2026-01-14"],
            [None, "attributions/receipt-1.json"],
            id="transfer-cannot-claim-receipt",
        ),
    ],
)
def test_csv_assigns_only_unambiguous_attributions(tmp_path, bank_rows, receipt_dates, expected_matches):
    csv_path = tmp_path / "statement.csv"
    csv_path.write_text(
        "date,transfer,payee,narration,amount,currency\n"
        + "".join(f"{row},Example Merchant,Row {index},-42.50,USD\n" for index, row in enumerate(bank_rows, 1)),
        encoding="utf-8",
    )
    attrs_dir = tmp_path / "attributions"
    attrs_dir.mkdir()
    for index, receipt_date in enumerate(receipt_dates, 1):
        receipt_id = f"receipt-{index}"
        (attrs_dir / f"{receipt_id}.json").write_text(
            json.dumps(
                {
                    "id": receipt_id,
                    "date": receipt_date,
                    "amount": "42.50",
                    "currency": "USD",
                    "merchant": "Example Merchant",
                    "category": "Expenses:Shopping",
                }
            ),
            encoding="utf-8",
        )

    mod = _load_csv_module()
    output = mod.convert_csv(csv_path, "Assets:Checking", attributions_dir=attrs_dir)
    ledger_path = tmp_path / "check.beancount"
    ledger_path.write_text(ACCOUNTS_BEANCOUNT + "\n" + output, encoding="utf-8")
    entries, errors, _options = load_file(str(ledger_path))

    assert errors == []
    transactions = [entry for entry in entries if isinstance(entry, Transaction)]
    assert [txn.meta.get("attribution") for txn in transactions] == expected_matches
    for txn, row, match in zip(transactions, bank_rows, expected_matches, strict=True):
        assert txn.meta["source"] == "statement.csv"
        if row.endswith(",true"):
            assert txn.postings[1].account == "Assets:Transfers:InTransit"
        elif match is None:
            assert txn.postings[1].account == "Expenses:Uncategorized"
        else:
            assert txn.postings[1].account == "Expenses:Shopping"


def test_csv_to_beancount_cli_subprocess(tmp_path):
    csv_path = tmp_path / "statement.csv"
    csv_path.write_text(
        "date, payee, narration, amount, currency\n2026-01-15, Example Grocer, Weekly order, -42.50, USD\n",
        encoding="utf-8",
    )
    attrs_dir = tmp_path / "attributions"
    attrs_dir.mkdir()
    (attrs_dir / "grocer.json").write_text(
        json.dumps(
            {
                "id": "grocer",
                "date": "2026-01-15",
                "amount": "42.50",
                "currency": "USD",
                "merchant": "Example Grocer",
                "category": "Expenses:Food:Groceries",
                "url": "https://example.test/mail/#inbox/example",
            }
        ),
        encoding="utf-8",
    )

    result = subprocess.run(
        [
            sys.executable,
            str(CSV_SCRIPT),
            str(csv_path),
            "Assets:Checking",
            "--attributions-dir",
            str(attrs_dir),
            "--expected-rows",
            "1",
            "--expected-sum",
            "-42.50",
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=15,
    )

    assert result.returncode == 0, result.stderr
    assert 'attribution: "attributions/grocer.json"' in result.stdout
    assert "Expenses:Food:Groceries  42.50 USD" in result.stdout
    assert len(re.findall(r'fingerprint: "[0-9a-f]{16}"', result.stdout)) == 1

    ledger_path = tmp_path / "check.beancount"
    ledger_path.write_text(ACCOUNTS_BEANCOUNT + "\n" + result.stdout, encoding="utf-8")
    entries, errors, _options = load_file(str(ledger_path))
    assert errors == []
    (transaction,) = [entry for entry in entries if isinstance(entry, Transaction)]
    assert transaction.meta["source"] == "statement.csv"
    assert transaction.meta["url"] == "https://example.test/mail/#inbox/example"
    assert "receipt" not in transaction.meta


def test_csv_to_beancount_rejects_row_count_and_sum_mismatch(tmp_path):
    mod = _load_csv_module()

    csv_path = tmp_path / "statement.csv"
    csv_path.write_text(
        "date,payee,narration,amount,currency\n2026-01-15,Example Cafe,Coffee,-5.25,USD\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="Row count mismatch"):
        mod.convert_csv(csv_path, "Assets:Checking", expected=(2, Decimal("-5.25")))

    with pytest.raises(ValueError, match="Penny-sum mismatch"):
        mod.convert_csv(csv_path, "Assets:Checking", expected=(1, Decimal("-5.24")))


def test_ledger_check_has_pep723_header_and_compiles(tmp_path):
    source = LEDGER_CHECK_SCRIPT.read_text(encoding="utf-8")
    assert source.startswith("# /// script\n")
    assert 'requires-python = ">=3.11"' in source
    assert "beancount" in source

    cfile = tmp_path / "ledger_check.pyc"
    py_compile.compile(str(LEDGER_CHECK_SCRIPT), cfile=str(cfile), doraise=True)
    assert cfile.is_file()


def test_ledger_check_clean_ledger(tmp_path: Path):
    (tmp_path / "accounts.beancount").write_text(ACCOUNTS_BEANCOUNT, encoding="utf-8")
    imports_dir = tmp_path / "imports"
    imports_dir.mkdir()
    (imports_dir / "jan.beancount").write_text(
        """\
2026-01-10 * "Example Bank" "Transfer out"
  fingerprint: "aaaa1111bbbb2222"
  attribution: "attributions/a.json"
  Assets:Checking  -100.00 USD
  Assets:Transfers:InTransit  100.00 USD

2026-01-12 * "Example Bank" "Transfer in"
  fingerprint: "cccc3333dddd4444"
  Assets:Transfers:InTransit  -100.00 USD
  Assets:Savings  100.00 USD
""",
        encoding="utf-8",
    )
    main_path = tmp_path / "main.beancount"
    main_path.write_text(
        'include "accounts.beancount"\ninclude "imports/jan.beancount"\n',
        encoding="utf-8",
    )
    attrs_dir = tmp_path / "attributions"
    attrs_dir.mkdir()
    (attrs_dir / "a.json").write_text(json.dumps({"date": "2026-01-01"}), encoding="utf-8")

    mod = _load_ledger_check_module()
    assert mod.check_ledger(main_path, as_of=date(2026, 3, 1)) == []


def test_ledger_check_reports_loader_transit_duplicate_and_stale_attribution(tmp_path: Path):
    (tmp_path / "accounts.beancount").write_text(ACCOUNTS_BEANCOUNT, encoding="utf-8")
    imports_dir = tmp_path / "imports"
    imports_dir.mkdir()
    (imports_dir / "jan.beancount").write_text(
        """\
2026-01-01 * "Example Bank" "Unmatched transfer leg"
  fingerprint: "dup123456789abcd"
  Assets:Checking  -50.00 USD
  Assets:Transfers:InTransit  50.00 USD
""",
        encoding="utf-8",
    )
    (imports_dir / "feb.beancount").write_text(
        """\
2026-01-02 * "Example Grocer" "Duplicate fingerprint entry"
  fingerprint: "dup123456789abcd"
  Assets:Checking  -20.00 USD
  Expenses:Food:Groceries  20.00 USD

2026-01-03 * "Broken" "Missing posting balance"
  Assets:Checking  -10.00 USD
  Expenses:Food:Groceries  12.00 USD
""",
        encoding="utf-8",
    )
    main_path = tmp_path / "main.beancount"
    main_path.write_text(
        'include "accounts.beancount"\ninclude "imports/jan.beancount"\ninclude "imports/feb.beancount"\n',
        encoding="utf-8",
    )
    attrs_dir = tmp_path / "attributions"
    attrs_dir.mkdir()
    (attrs_dir / "stale.json").write_text(json.dumps({"date": "2026-01-01"}), encoding="utf-8")
    (attrs_dir / "fresh.json").write_text(json.dumps({"date": "2026-02-10"}), encoding="utf-8")

    mod = _load_ledger_check_module()
    issues = mod.check_ledger(main_path, as_of=date(2026, 2, 15))

    assert any("beancount:" in issue and "feb.beancount" in issue for issue in issues)
    assert any("non-zero aged balance 50.00 USD" in issue for issue in issues)
    assert any("duplicate fingerprint 'dup123456789abcd' across files" in issue for issue in issues)
    assert any("unlinked attribution stale.json" in issue for issue in issues)
    assert not any("fresh.json" in issue for issue in issues)


def test_ledger_check_ages_transit_from_latest_nonzero_balance(tmp_path: Path):
    ledger_path = tmp_path / "main.beancount"
    ledger_path.write_text(
        ACCOUNTS_BEANCOUNT
        + """
2026-01-10 * "Example Bank" "Transfer out"
  Assets:Checking  -100.00 USD
  Assets:Transfers:InTransit  100.00 USD

2026-01-12 * "Example Bank" "Transfer in"
  Assets:Transfers:InTransit  -100.00 USD
  Assets:Savings  100.00 USD

2026-12-01 * "Example Bank" "New transfer out"
  Assets:Checking  -35.00 USD
  Assets:Transfers:InTransit  35.00 USD
""",
        encoding="utf-8",
    )

    result = subprocess.run(
        [sys.executable, str(LEDGER_CHECK_SCRIPT), str(ledger_path), "--as-of", "2026-12-02"],
        capture_output=True,
        text=True,
        check=False,
        timeout=15,
    )

    assert result.returncode == 1, result.stderr
    assert "non-zero balance 35.00 USD" in result.stderr
    assert "2026-12-01" in result.stderr
    assert re.search(r"\b1 days?\b", result.stderr)


SPLIT_INPUT = """\
;; Example card, 2026

2026-01-05 * "Example Grocer" "Weekly order"
  fingerprint: "00000000000000aa"
  Assets:Checking  -42.50 USD
  Expenses:Food:Groceries  32.50 USD
  Expenses:Shopping  10.00 USD

2026-01-31 * "Example Cafe" "Coffee"
  fingerprint: "00000000000000bb"
  Assets:Checking  -0.10 USD
  Expenses:Shopping  0.10 USD

2026-02-01 ! "Example Cafe" "Coffee"
  fingerprint: "00000000000000bb"
  Assets:Checking  -0.20 USD
  Expenses:Shopping  0.20 USD
"""


def _run_split(source: Path, out_dir: Path, *options: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SPLIT_SCRIPT), str(source), "--out-dir", str(out_dir), "--slug", "visa", *options],
        capture_output=True,
        text=True,
        check=False,
        timeout=15,
    )


def test_split_beancount_conserves_transactions_fingerprints_and_posting_sums(tmp_path: Path):
    source = tmp_path / "2026-visa.beancount"
    source.write_text(SPLIT_INPUT, encoding="utf-8")
    out_dir = tmp_path / "imports/2026-visa"

    result = _run_split(source, out_dir)

    assert result.returncode == 0, result.stderr
    assert {path.name for path in out_dir.iterdir()} == {
        "2026-01-visa.beancount",
        "2026-02-visa.beancount",
    }

    (tmp_path / "accounts.beancount").write_text(ACCOUNTS_BEANCOUNT, encoding="utf-8")
    main = tmp_path / "main.beancount"
    main.write_text(
        'include "accounts.beancount"\ninclude "imports/2026-visa/*.beancount"\n',
        encoding="utf-8",
    )
    entries, errors, _options = load_file(str(main))
    assert errors == []
    transactions = [entry for entry in entries if isinstance(entry, Transaction)]

    assert [(txn.date, Path(txn.meta["filename"]).name) for txn in transactions] == [
        (date(2026, 1, 5), "2026-01-visa.beancount"),
        (date(2026, 1, 31), "2026-01-visa.beancount"),
        (date(2026, 2, 1), "2026-02-visa.beancount"),
    ]
    assert sorted(txn.meta["fingerprint"] for txn in transactions) == [
        "00000000000000aa",
        "00000000000000bb",
        "00000000000000bb",
    ]
    sums: dict[str, Decimal] = {}
    for txn in transactions:
        for posting in txn.postings:
            assert posting.units is not None and posting.units.number is not None
            sums[posting.account] = sums.get(posting.account, Decimal(0)) + posting.units.number
    assert sums == {
        "Assets:Checking": Decimal("-42.80"),
        "Expenses:Food:Groceries": Decimal("32.50"),
        "Expenses:Shopping": Decimal("10.30"),
    }


def test_split_beancount_rejects_directives_that_it_would_drop(tmp_path: Path):
    source = tmp_path / "2026-visa.beancount"
    source.write_text("2026-01-01 open Assets:Checking USD\n\n" + SPLIT_INPUT, encoding="utf-8")
    out_dir = tmp_path / "out"

    result = _run_split(source, out_dir)

    assert result.returncode != 0
    assert "open Assets:Checking" in result.stderr
    assert not out_dir.exists()


def test_split_beancount_overwrites_existing_files_only_with_force(tmp_path: Path):
    source = tmp_path / "2026-visa.beancount"
    source.write_text(SPLIT_INPUT, encoding="utf-8")
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    january = out_dir / "2026-01-visa.beancount"
    february = out_dir / "2026-02-visa.beancount"
    february.write_text(";; Later addition\n", encoding="utf-8")

    refused = _run_split(source, out_dir)

    assert refused.returncode != 0
    assert "2026-02-visa.beancount" in refused.stderr
    assert february.read_text(encoding="utf-8") == ";; Later addition\n"
    assert not january.exists()

    forced = _run_split(source, out_dir, "--force")

    assert forced.returncode == 0, forced.stderr
    assert january.is_file()
    assert "2026-02-01" in february.read_text(encoding="utf-8")
    assert "Later addition" not in february.read_text(encoding="utf-8")


def test_beancount_budget_gated_off_for_local_hosts_but_authored_is_materialized(tmp_path: Path):
    machine = Machine(tmp_path)
    machine.apply()

    authored_scripts = machine.home / ROOT / "authored/dotfiles/beancount-budget/skills/beancount-ingest/scripts"
    assert (authored_scripts / "csv_to_beancount.py").is_file()
    assert (authored_scripts / "ledger_check.py").is_file()
    assert (authored_scripts / "split_beancount.py").is_file()

    for host in ("claude", "codex", "cursor", "antigravity"):
        built_plugin = machine.home / ROOT / f"built/{host}/dotfiles/plugins/beancount-budget"
        assert not built_plugin.exists(), f"Expected beancount-budget to be gated off for {host}"
