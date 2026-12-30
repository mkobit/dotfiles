"""Check a private vault and save the reports in it, where other agents can read them.

The private ~/.config/vault-validation/config.json has these keys:

- vault: absolute path of the vault
- notes_report, ledger, report: paths in the vault for the note report, the ledger, and the ledger report
- stage: absolute path of a folder outside the vault, on the same file system
- skip_root_folders: optional list of root folders that other apps own
"""

import json
from pathlib import Path
from typing import TypedDict

from vault_validation.ledger import check_ledger
from vault_validation.notes import check_notes


class Settings(TypedDict, total=False):
    vault: str
    notes_report: str
    ledger: str
    report: str
    stage: str
    skip_root_folders: list[str]


def _save(report: Path, payload: dict[str, object], stage: Path) -> None:
    """Replace the report only when its content changes, so that the vault does not sync it again."""
    content = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    if report.is_file() and report.read_text(encoding="utf-8") == content:
        return
    report.parent.mkdir(parents=True, exist_ok=True)
    staged = stage / report.name
    staged.write_text(content, encoding="utf-8")
    staged.replace(report)


def main() -> None:
    settings: Settings = json.loads((Path.home() / ".config/vault-validation/config.json").read_text(encoding="utf-8"))
    vault = Path(settings["vault"])
    stage = Path(settings["stage"])
    # Agents replace the root notes, so use the Obsidian folder to confirm that the vault is there.
    if not (vault / ".obsidian").is_dir():
        raise SystemExit("The configured vault is unavailable")

    notes = check_notes(vault, settings.get("skip_root_folders", []))
    _save(vault / settings["notes_report"], notes, stage)
    print(f"Notes: {notes['status']}. Checked: {notes['files_checked']}.")

    ledger = check_ledger(vault, vault / settings["ledger"])
    _save(vault / settings["report"], ledger, stage)
    print(f"Ledger: {ledger['status']}.")


if __name__ == "__main__":
    main()
