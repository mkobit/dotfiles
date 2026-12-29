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
from beancount.loader import load_file
from test_ai_content_apply import ROOT, Machine

REPO_ROOT = Path(__file__).resolve().parents[2]
PLUGIN_TOML = REPO_ROOT / "src/chezmoi/.chezmoidata/ai/authored_plugins/dotfiles/beancount-budget.toml"
SKILL_DIR = (
    REPO_ROOT
    / "src/chezmoi/dot_local/share/dotfiles-ai/exact_authored/exact_dotfiles"
    / "exact_beancount-budget/exact_skills/exact_beancount-ingest"
)
CSV_SCRIPT = SKILL_DIR / "exact_scripts/csv_to_beancount.py"
LEDGER_CHECK_SCRIPT = SKILL_DIR / "exact_scripts/ledger_check.py"

ACCOUNTS_BEANCOUNT = """\
option "operating_currency" "USD"
2025-01-01 open Assets:Checking USD
2025-01-01 open Assets:Savings USD
2025-01-01 open Assets:Transfers:InTransit USD
2025-01-01 open Expenses:Food:Groceries USD
2025-01-01 open Expenses:Shopping USD
2025-01-01 open Expenses:Uncategorized USD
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
    _entries, errors, _options = load_file(str(ledger_path))
    assert errors == []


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
    _entries, errors, _options = load_file(str(ledger_path))
    assert errors == []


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


def test_beancount_budget_gated_off_for_local_hosts_but_authored_is_materialized(tmp_path: Path):
    machine = Machine(tmp_path)
    machine.apply()

    authored_scripts = machine.home / ROOT / "authored/dotfiles/beancount-budget/skills/beancount-ingest/scripts"
    assert (authored_scripts / "csv_to_beancount.py").is_file()
    assert (authored_scripts / "ledger_check.py").is_file()

    for host in ("claude", "codex", "cursor", "antigravity"):
        built_plugin = machine.home / ROOT / f"built/{host}/dotfiles/plugins/beancount-budget"
        assert not built_plugin.exists(), f"Expected beancount-budget to be gated off for {host}"
