"""Run ledger_check.py from the beancount-ingest skill. The ledger rules are in the skill."""

import subprocess
import sys
from pathlib import Path

LEDGER_CHECK = Path(
    ".local/share/dotfiles-ai/authored/dotfiles/beancount-budget/skills/beancount-ingest/scripts/ledger_check.py"
)


def check_ledger(vault: Path, ledger: Path) -> dict[str, object]:
    """Return a report with no run time, so that the same findings give the same content."""
    script = Path.home() / LEDGER_CHECK
    for required in (script, ledger):
        if not required.is_file():
            raise SystemExit(f"Not found: {required}")
    # The skill script needs beancount, which this environment has.
    result = subprocess.run([sys.executable, script, ledger], capture_output=True, text=True, timeout=240, check=False)
    issues = [line.replace(f"{vault}/", "") for line in result.stderr.splitlines()]
    status = "ok" if result.returncode == 0 else "needs-attention"
    return {"version": 2, "status": status, "issues": issues}
