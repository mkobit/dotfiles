import json
from pathlib import Path

import pytest

from vault_validation.main import main

VALID = """\
---
meta:
  created: "2025-01-01T09:00:00-06:00"
  kind: concept
  lifecycle: active
  authorship: ai
---
Body
"""
CREATED_ERROR = "Expected YYYY-MM-DDTHH:MM:SS±HH:MM in meta.created"
NOTES_REPORT = ".automations/reports/notes.json"
LEDGER_REPORT = "finance/ledger.json"


@pytest.fixture
def vault(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "home"
    vault = tmp_path / "vault"
    stage = tmp_path / "stage"
    checker = (
        home
        / ".local/share/dotfiles-ai/authored/dotfiles/beancount-budget/skills/beancount-ingest/scripts/ledger_check.py"
    )
    for folder in (home / ".config/vault-validation", checker.parent, vault / ".obsidian", vault / "finance", stage):
        folder.mkdir(parents=True)
    # This check reports each ledger line that starts with "bad".
    checker.write_text(
        "import sys\nfrom pathlib import Path\n"
        "bad = [f'{sys.argv[1]}: {x}' for x in Path(sys.argv[1]).read_text().splitlines() if x.startswith('bad')]\n"
        "print('\\n'.join(bad), file=sys.stderr, end='')\nsys.exit(bool(bad))\n",
        encoding="utf-8",
    )
    (home / ".config/vault-validation/config.json").write_text(
        json.dumps(
            {
                "vault": str(vault),
                "notes_report": NOTES_REPORT,
                "ledger": "finance/main.beancount",
                "report": LEDGER_REPORT,
                "stage": str(stage),
                "skip_root_folders": ["other-app"],
            }
        ),
        encoding="utf-8",
    )
    (vault / "AGENTS.md").write_text(VALID, encoding="utf-8")
    (vault / "finance/main.beancount").write_text("", encoding="utf-8")
    monkeypatch.setenv("HOME", str(home))
    return vault


def _write(vault: Path, path: str, content: str) -> None:
    note = vault / path
    note.parent.mkdir(parents=True, exist_ok=True)
    note.write_text(content, encoding="utf-8")


def _report(vault: Path, path: str) -> dict[str, object]:
    return json.loads((vault / path).read_text(encoding="utf-8"))


def test_valid_vault_is_ok(vault):
    main()

    assert _report(vault, NOTES_REPORT) == {"version": 1, "status": "ok", "files_checked": 1, "errors": []}
    assert _report(vault, LEDGER_REPORT) == {"version": 2, "status": "ok", "issues": []}


@pytest.mark.parametrize(
    ("content", "messages"),
    [
        ("No frontmatter\n", ["Missing YAML frontmatter"]),
        ("---\nmeta:\n", ["YAML frontmatter has no closing delimiter"]),
        ("---\n@type: x\n---\n", ["Invalid YAML at line 2"]),
        ("---\ntags: []\n---\n", ["Expected a meta mapping"]),
        (VALID.replace("-06:00", ""), [CREATED_ERROR]),
        (VALID.replace("-06:00", "Z"), [CREATED_ERROR]),
        (VALID.replace("2025-01-01", "2025-02-30"), [CREATED_ERROR]),
        (VALID.replace('"', ""), []),
        (
            VALID.replace("  kind", '  updated: ""\n  generated:\n    at: 2025-01-01\n  verified:\n    at: x\n  kind'),
            [
                "Expected YYYY-MM-DDTHH:MM:SS±HH:MM in meta.updated",
                "Expected YYYY-MM-DDTHH:MM:SS±HH:MM in meta.generated.at",
                "Expected YYYY-MM-DDTHH:MM:SS±HH:MM in meta.verified.at",
            ],
        ),
        (
            VALID.replace("concept", '""').replace("active", "old").replace("authorship: ai", "authorship: robot"),
            [
                "Expected a nonempty meta.kind",
                "Invalid or missing meta.lifecycle",
                "Invalid or missing meta.authorship",
            ],
        ),
    ],
)
def test_note_findings(vault, content, messages):
    _write(vault, "tech/note.md", content)

    main()

    assert _report(vault, NOTES_REPORT)["errors"] == [{"path": "tech/note.md", "message": m} for m in messages]


def test_skips_folders_that_are_not_maintained_notes(vault):
    for path in (".trash/a.md", "tech/_staging/a.md", "other-app/a.md", "tech/.hidden.md", "tech/a.txt"):
        _write(vault, path, "invalid")
    _write(vault, "tech/other-app/a.md", "invalid")

    main()

    assert _report(vault, NOTES_REPORT) == {
        "version": 1,
        "status": "needs-attention",
        "files_checked": 2,
        "errors": [{"path": "tech/other-app/a.md", "message": "Missing YAML frontmatter"}],
    }


def test_ledger_issues_use_vault_paths(vault):
    (vault / "finance/main.beancount").write_text("bad entry\n", encoding="utf-8")

    main()

    assert _report(vault, LEDGER_REPORT) == {
        "version": 2,
        "status": "needs-attention",
        "issues": ["finance/main.beancount: bad entry"],
    }


def test_writes_reports_only_when_findings_change(vault):
    reports = [vault / NOTES_REPORT, vault / LEDGER_REPORT]
    main()
    first = [(r.stat().st_ino, r.stat().st_mtime_ns) for r in reports]

    main()
    assert [(r.stat().st_ino, r.stat().st_mtime_ns) for r in reports] == first

    _write(vault, "tech/note.md", "invalid")
    main()
    assert _report(vault, NOTES_REPORT)["status"] == "needs-attention"
    assert (reports[1].stat().st_ino, reports[1].stat().st_mtime_ns) == first[1]


def test_unavailable_vault_does_not_write_reports(vault):
    (vault / ".obsidian").rmdir()

    with pytest.raises(SystemExit, match="unavailable"):
        main()

    assert not (vault / NOTES_REPORT).exists()
