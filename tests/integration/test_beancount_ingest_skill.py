"""Validate the migrated beancount-ingest skill, references, and scripts."""

import importlib.util
import json
import py_compile
import re
import subprocess
import sys
import types
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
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


def _install_fake_beancount(monkeypatch: pytest.MonkeyPatch, load_result):
    @dataclass
    class FakeUnits:
        number: Decimal | None
        currency: str

    @dataclass
    class FakePosting:
        account: str
        units: FakeUnits | None

    @dataclass
    class FakeTransaction:
        date: date
        postings: list[FakePosting]
        meta: dict[str, object]

    @dataclass
    class FakeError:
        source: dict[str, object]
        message: str

    beancount_mod = types.ModuleType("beancount")
    core_mod = types.ModuleType("beancount.core")
    data_mod = types.ModuleType("beancount.core.data")
    loader_mod = types.ModuleType("beancount.loader")

    data_mod.Directive = object  # type: ignore[attr-defined]
    data_mod.Transaction = FakeTransaction  # type: ignore[attr-defined]
    loader_mod.load_file = lambda _path: load_result  # type: ignore[attr-defined]

    monkeypatch.setitem(sys.modules, "beancount", beancount_mod)
    monkeypatch.setitem(sys.modules, "beancount.core", core_mod)
    monkeypatch.setitem(sys.modules, "beancount.core.data", data_mod)
    monkeypatch.setitem(sys.modules, "beancount.loader", loader_mod)

    return FakeTransaction, FakePosting, FakeUnits, FakeError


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


def test_skill_documents_bootstrap_and_uvx_commands():
    content = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
    assert "pip install --only-binary=:all: beancount" in content
    assert "uvx --from beancount bean-check" in content
    assert "uvx --from beanquery bean-query" in content
    assert "uv run --script scripts/ledger_check.py" in content
    assert "uvx --with beancount python scripts/ledger_check.py" in content
    assert "uv run --no-project scripts/csv_to_beancount.py" in content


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


def test_ledger_check_clean_ledger(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    txn_cls, posting_cls, units_cls, _err_cls = _install_fake_beancount(monkeypatch, ([], [], {}))
    entries = [
        txn_cls(
            date=date(2026, 1, 10),
            postings=[
                posting_cls("Assets:Transfers:InTransit", units_cls(Decimal("100.00"), "USD")),
                posting_cls("Assets:Transfers:InTransit", units_cls(Decimal("-100.00"), "USD")),
            ],
            meta={
                "fingerprint": "aaaa1111bbbb2222",
                "filename": "main.beancount",
                "lineno": 1,
                "attribution": "a.json",
            },
        )
    ]
    attrs_dir = tmp_path / "attributions"
    attrs_dir.mkdir()
    (attrs_dir / "a.json").write_text(json.dumps({"date": "2026-01-01"}), encoding="utf-8")
    monkeypatch.setattr(sys.modules["beancount.loader"], "load_file", lambda _path: (entries, [], {}))

    mod = _load_module("ledger_check", LEDGER_CHECK_SCRIPT)
    assert mod.check_ledger(tmp_path / "main.beancount", as_of=date(2026, 3, 1)) == []


def test_ledger_check_reports_loader_transit_duplicate_and_stale_attribution(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
):
    txn_cls, posting_cls, units_cls, err_cls = _install_fake_beancount(monkeypatch, ([], [], {}))
    entries = [
        txn_cls(
            date=date(2026, 1, 1),
            postings=[posting_cls("Assets:Transfers:InTransit", units_cls(Decimal("50.00"), "USD"))],
            meta={"fingerprint": "dup123456789abcd", "filename": "imports/jan.beancount", "lineno": 10},
        ),
        txn_cls(
            date=date(2026, 1, 2),
            postings=[posting_cls("Expenses:Food:Groceries", units_cls(Decimal("20.00"), "USD"))],
            meta={"fingerprint": "dup123456789abcd", "filename": "imports/feb.beancount", "lineno": 4},
        ),
    ]
    errors = [err_cls(source={"filename": "main.beancount", "lineno": 7}, message="parse error")]
    attrs_dir = tmp_path / "attributions"
    attrs_dir.mkdir()
    (attrs_dir / "stale.json").write_text(json.dumps({"date": "2026-01-01"}), encoding="utf-8")
    (attrs_dir / "fresh.json").write_text(json.dumps({"date": "2026-02-10"}), encoding="utf-8")
    monkeypatch.setattr(sys.modules["beancount.loader"], "load_file", lambda _path: (entries, errors, {}))

    mod = _load_module("ledger_check", LEDGER_CHECK_SCRIPT)
    issues = mod.check_ledger(tmp_path / "main.beancount", as_of=date(2026, 2, 15))

    assert any("beancount: main.beancount:7: parse error" in issue for issue in issues)
    assert any("non-zero aged balance 50.00 USD" in issue for issue in issues)
    assert any("duplicate fingerprint 'dup123456789abcd' across files" in issue for issue in issues)
    assert any("unlinked attribution stale.json" in issue for issue in issues)
    assert not any("fresh.json" in issue for issue in issues)


def test_materialized_skill_preserves_scripts_directory(tmp_path: Path):
    machine = Machine(tmp_path)
    machine.apply()
    scripts_dir = machine.home / ROOT / "built/claude/dotfiles/plugins/beancount-budget/skills/beancount-ingest/scripts"
    assert (scripts_dir / "csv_to_beancount.py").is_file()
    assert (scripts_dir / "ledger_check.py").is_file()
