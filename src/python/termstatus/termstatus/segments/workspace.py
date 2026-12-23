from pathlib import Path

from rich.text import Text

from termstatus.layout import Segment, SegmentGenerationResult
from termstatus.segments.constants import LIGHT_BLUE, RESET, get_icon

# The number of terminal cells that the directory can use.
DIRECTORY_MAX_WIDTH = 32


def display_path(path: Path) -> str:
    """Keeps the home marker and the last directory. An ellipsis replaces the rest."""
    home = Path.home()
    if path == home:
        return "~"
    in_home = path.is_relative_to(home)
    parts = path.relative_to(home).parts if in_home else path.parts[1:]
    prefix = "~/" if in_home else "/"
    short = prefix + "/".join(parts)
    if len(parts) > 2 or Text(short).cell_len > DIRECTORY_MAX_WIDTH:
        short = f"{prefix if in_home else ''}…/{parts[-1]}" if len(parts) > 1 else short
    text = Text(short)
    text.truncate(DIRECTORY_MAX_WIDTH, overflow="ellipsis")
    return text.plain


def format_directory(cwd: Path) -> list[SegmentGenerationResult]:
    cwd_link = f"\033]8;;file://{cwd}\033\\{display_path(cwd)}\033]8;;\033\\"
    return [
        SegmentGenerationResult(
            line=2, index=5, column=0, generator="internal.workspace", segment=Segment(text=get_icon("dir"))
        ),
        SegmentGenerationResult(
            line=2,
            index=5,
            column=1,
            generator="internal.workspace",
            segment=Segment(text=f"{LIGHT_BLUE}{cwd_link}{RESET}"),
        ),
    ]


def format_obsidian_vault(cwd: Path) -> list[SegmentGenerationResult]:
    current = cwd
    while current != current.parent:
        if (current / ".obsidian").is_dir():
            vault_name = current.name
            return [
                SegmentGenerationResult(
                    line=2,
                    index=40,
                    column=4,
                    generator="internal.workspace",
                    segment=Segment(text=f"{LIGHT_BLUE}{get_icon('obsidian')} {vault_name}{RESET}"),
                )
            ]
        current = current.parent
    return []
