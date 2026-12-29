"""Validate the migrated beancount-ingest skill, references, and scripts."""

import importlib.util
import json
import py_compile
import re
import sys
from decimal import Decimal
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
PLUGIN_TOML = REPO_ROOT / "src/chezmoi/.chezmoidata/ai/authored_plugins/dotfiles/beancount-budget.toml"
SKILL_DIR = (
    REPO_ROOT
    / "src/chezmoi/dot_local/share/dotfiles-ai/exact_authored/exact_dotfiles"
    / "exact_beancount-budget/exact_skills/exact_beancount-ingest"
)
CSV_SCRIPT = SKILL_DIR / "exact_scripts/csv_to_beancount.py"
LEDGER_CHECK_SCRIPT = SKILL_DIR / "exact_scripts/ledger_check.py"


def _load_csv_module():
    spec = importlib.util.spec_from_file_location("csv_to_beancount", CSV_SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # Register in sys.modules before exec so @dataclass(slots=True) can resolve string annotations.
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop(spec.name, None)
    return module


def test_plugin_and_skill_files_exist():
    assert PLUGIN_TOML.is_file()
    assert "[ai.authored_plugins.dotfiles.beancount-budget]" in PLUGIN_TOML.read_text(encoding="utf-8")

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


def test_csv_to_beancount_converts_splits_and_transfers_deterministically(tmp_path):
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
