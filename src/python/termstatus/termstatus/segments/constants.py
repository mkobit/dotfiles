import os
from typing import Literal, NamedTuple


class IconPair(NamedTuple):
    nerd_font: str
    fallback: str


RESET = "\033[0m"
BOLD = "\033[1m"
DIM = "\033[2m"
ITALIC = "\033[3m"
UNDERLINE = "\033[4m"

BLACK = "\033[30m"
RED = "\033[31m"
GREEN = "\033[32m"
YELLOW = "\033[33m"
BLUE = "\033[34m"
MAGENTA = "\033[35m"
CYAN = "\033[36m"
WHITE = "\033[37m"

BRIGHT_RED = "\033[91m"
BRIGHT_GREEN = "\033[92m"
ORANGE = "\033[38;5;208m"
CLAUDE_ORANGE = "\033[38;5;173m"
AMBER = "\033[38;5;214m"
SKY_BLUE = "\033[38;5;75m"
LIGHT_BLUE = "\033[38;5;117m"
PINK = "\033[38;5;212m"
LAVENDER = "\033[38;5;183m"
DARK_GREY = "\033[90m"


def use_icons() -> bool:
    """Returns True if the terminal supports icons, checking environment."""
    return (
        os.environ.get("CLAUDE_STATUSLINE_NO_ICONS", "0") != "1" and os.environ.get("TERMSTATUS_NO_ICONS", "0") != "1"
    )


IconKey = Literal[
    "dir",
    "branch",
    "detached",
    "remote",
    "github",
    "gitlab",
    "dirty",
    "clean",
    "staged",
    "untracked",
    "stash",
    "timer",
    "dot",
    "cost",
    "limits",
    "effort",
    "time",
    "sandbox",
    "context",
    "tasks",
    "input",
    "status",
    "spend",
    "tokens",
    "robot",
    "fast",
    "worktree",
    "obsidian",
    "chezmoi",
    "git",
]

ICONS: dict[IconKey, IconPair] = {
    # key: (nerdfont, emoji)
    "dir": IconPair("\uf115", "📁"),
    "branch": IconPair("\ue0a0", "🪾"),
    "detached": IconPair("➦", "➦"),
    "remote": IconPair("\uf0c1", "🔗"),
    "github": IconPair("\ue709", ""),
    "gitlab": IconPair("\uf296", ""),
    "dirty": IconPair("\uf040", "!"),
    "clean": IconPair("\uf058", "✓"),
    "staged": IconPair("\uf067", "+"),
    "untracked": IconPair("\uf128", "?"),
    "stash": IconPair("\uf01c", "$"),
    "timer": IconPair("\U000f0954", "⏱"),
    "dot": IconPair("\uf444", "·"),
    "cost": IconPair("\uf09d", "💳"),
    "effort": IconPair("\U000f09d1", "effort"),
    "time": IconPair("\U000f0954", "time"),
    "sandbox": IconPair("\uf132", "sandbox"),
    "context": IconPair("\U000f035b", "context"),
    "tasks": IconPair("\uf0ae", "tasks"),
    "input": IconPair("\uf11c", "input"),
    "status": IconPair("\uf06a", "status"),
    "spend": IconPair("\uf09d", "cost"),
    "limits": IconPair("\U000f029a", "⏲"),
    "tokens": IconPair("\uf4a5", "⚡"),
    "fast": IconPair("\uf0e7", "⚡"),
    "robot": IconPair("\U000f06a9", "🤖"),
    "worktree": IconPair("\uf1bb", "🌳"),
    "obsidian": IconPair("\ue65d", "🟣"),
    "chezmoi": IconPair("\U000f0112", "⚙"),
    "git": IconPair("\ue702", "git"),
}


def get_icon(key: IconKey) -> str:
    """Returns the nerd font icon or emoji fallback based on environment."""
    icon_pair = ICONS[key]
    return icon_pair.nerd_font if use_icons() else icon_pair.fallback


_EFFORT_STYLES = {
    "minimal": DIM,
    "low": DIM,
    "medium": LIGHT_BLUE,
    "high": LAVENDER,
    "xhigh": BOLD + PINK,
}
# The top level gets one color for each letter.
_MAX_EFFORT_COLORS = (PINK, LAVENDER, LIGHT_BLUE)


def effort_style(level: str) -> str:
    """The style of the icon for an effort level."""
    key = level.strip().lower()
    return BOLD + PINK if key == "max" else _EFFORT_STYLES.get(key, DIM)


def format_effort(level: str) -> str:
    if level.strip().lower() == "max":
        letters = (f"{BOLD}{_MAX_EFFORT_COLORS[i % len(_MAX_EFFORT_COLORS)]}{char}" for i, char in enumerate(level))
        return f"{''.join(letters)}{RESET}"
    return f"{effort_style(level)}{level}{RESET}"


DIVIDER_DOT = " • "
# Separates the parts of a stat value. Each part gets its own column.
STAT_SEPARATOR = "\t"


def stat_value(number: str, *, icon: str = "", extra: str = "") -> str:
    return STAT_SEPARATOR.join((icon, number, extra))


DIVIDER_BAR = " │ "

# nf-md-battery_* icons (remaining context, 10% increments)
# U+F0079 = nf-md-battery (100%), U+F008E = nf-md-battery_outline (0%)
_BATTERY_ICONS_NERD = [
    "\U000f008e",  # 0%  — outline/empty
    "\U000f007a",  # 10%
    "\U000f007b",  # 20%
    "\U000f007c",  # 30%
    "\U000f007d",  # 40%
    "\U000f007e",  # 50%
    "\U000f007f",  # 60%
    "\U000f0080",  # 70%
    "\U000f0081",  # 80%
    "\U000f0082",  # 90%
    "\U000f0079",  # 100% — full
]
_BATTERY_ICONS_FALLBACK = ["_", "1", "2", "3", "4", "5", "6", "7", "8", "9", "#"]


def get_battery_icon(remaining_pct: float) -> str:
    """Returns the battery icon for the given remaining percentage (0-100)."""
    index = round(max(0.0, min(100.0, remaining_pct)) / 10)
    icons = _BATTERY_ICONS_NERD if use_icons() else _BATTERY_ICONS_FALLBACK
    return icons[index]
