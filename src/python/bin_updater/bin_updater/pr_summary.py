"""Format release metadata for binary update pull requests."""

from datetime import UTC, datetime
from io import StringIO

RELEASE_NOTES_OPEN = "<details>\n<summary>Release notes</summary>"
RELEASE_NOTES_CLOSE = "</details>"


def release_notes_details(notes: str) -> str:
    return f"{RELEASE_NOTES_OPEN}\n\n{notes}\n\n{RELEASE_NOTES_CLOSE}"


def release_date(published_at: str) -> datetime:
    date = datetime.fromisoformat(published_at)
    return date.replace(tzinfo=UTC) if date.tzinfo is None else date.astimezone(UTC)


def update_title(name: str, old: str, new: str) -> str:
    return f"chore(deps): bump {name} from {old} to {new}"


def update_table(old: str, new: str, published_at: str, cooldown_seconds: int) -> str:
    date = release_date(published_at).date().isoformat()
    return (
        "| Current version | Target version | Target release date (UTC) | Cooldown |\n"
        "| --- | --- | --- | --- |\n"
        f"| `{old}` | `{new}` | {date} | `{cooldown_seconds // 86400}d` |"
    )


def quote_markdown(markdown: str) -> str:
    """Quote Markdown while preserving its original line endings and content."""
    return "".join(("> " if line.rstrip("\r\n") else ">") + line for line in StringIO(markdown, newline=""))
