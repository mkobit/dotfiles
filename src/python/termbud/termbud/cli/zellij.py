from __future__ import annotations

import atexit
import contextlib
import os
import re
import subprocess
import sys
import termios
import tomllib
import tty
from pathlib import Path
from typing import NamedTuple, TypedDict

import typer
from rich.console import Console
from rich.table import Table

from termbud.lib.zellij import platform_cmds as _platform_cmds
from termbud.lib.zellij import zellij_action as _zellij

app = typer.Typer(help="Zellij subcommands")

_ANSI_ESCAPE = re.compile(r"\x1b(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")


class Pattern(TypedDict):
    label: str
    regex: str
    url: str
    prefix: str


class Match(NamedTuple):
    label: str
    value: str
    url_template: str
    prefix: str


_BUILTIN_PATTERNS: list[Pattern] = [
    {
        "label": "web",
        "regex": r'https?://[^\s<>"\']+[^\s<>"\',.:;!?)\']',
        "url": "{match}",
        "prefix": "",
    },
    {
        "label": "url",
        "regex": r'(?<!\w)(?!https?://)[a-zA-Z][a-zA-Z0-9+.-]*://[^\s<>"\']+[^\s<>"\',.:;!?)\']',
        "url": "{match}",
        "prefix": "",
    },
    {
        "label": "path",
        "regex": r'(?<![/:\w])((?:~|\.{1,2})?/[^\s<>"\',:;`|&\\]*[^\s<>"\',:;`|&\\()[\]{}.!?,])',
        "url": "{match}",
        "prefix": "",
    },
]


def _load_patterns(path: Path | None = None) -> list[Pattern]:
    if path is None:
        return []
    if not path.exists():
        return []
    with open(path, "rb") as f:
        data = tomllib.load(f)
    return [
        Pattern(
            label=p["label"],
            regex=p["regex"],
            url=p["url"],
            prefix=p.get("prefix", ""),
        )
        for p in data.get("patterns", {}).values()
    ]


def _default_patterns_file() -> Path:
    xdg = os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config"))
    return Path(xdg) / "termbud" / "patterns.toml"


def _extract(text: str, patterns: list[Pattern]) -> list[Match]:
    text = _ANSI_ESCAPE.sub("", text)
    seen: set[tuple[str, str]] = set()
    results: list[Match] = []
    for p in patterns:
        for m in re.finditer(p["regex"], text, re.MULTILINE):
            val = (m.group(1) if m.lastindex is not None else m.group(0)).strip()
            if not val:
                continue
            if (p["label"], val) not in seen:
                seen.add((p["label"], val))
                results.append(Match(p["label"], val, p["url"], p["prefix"]))
    return results


_DIM_CYAN = "\033[2;36m"
_RESET = "\033[0m"


def _fmt(label: str, display: str, label_width: int = 4) -> str:
    return f"{_DIM_CYAN}{label:>{label_width}}{_RESET}  {display}"


def _editor_cmd() -> str:
    return os.environ.get("VISUAL") or os.environ.get("EDITOR") or "nvim"


def _fzf_args(open_cmd: str, copy_cmd: str, editor: str) -> list[str]:
    return [
        "fzf",
        "--ansi",
        "--prompt",
        "pick> ",
        "--header",
        f"enter: insert  ctrl-o: open  ctrl-y: yank  ctrl-e: open in {editor}  esc: quit",
        "--delimiter",
        "\t",
        "--with-nth",
        "1",
        f"--bind=ctrl-o:execute-silent({open_cmd} {{2}})+clear-query",
        f"--bind=ctrl-y:execute-silent(printf '%s' {{3}} | {copy_cmd})",
        f"--bind=ctrl-e:execute({editor} {{3}})+abort",
        "--no-multi",
        "--layout",
        "reverse",
    ]


def _format_lines(matches: list[Match]) -> str:
    label_width = max(len(m.label) for m in matches)
    return "\n".join(
        _fmt(m.label, m.prefix + m.value, label_width)
        + f"\t{m.url_template.replace('{match}', m.value)}"
        + f"\t{m.prefix + m.value}"
        for m in matches
    )


@app.command("history-search")
def history_search(
    from_file: Path | None = typer.Option(
        None,
        "--from-file",
        help="Read captured pane text from file (written by DumpScreen before Run)",
    ),
    patterns_file: Path | None = typer.Option(
        None,
        "--patterns-file",
        "-p",
        help="Extra patterns TOML file (default: $XDG_CONFIG_HOME/termbud/patterns.toml)",
    ),
    open_cmd: str | None = typer.Option(None, "--open-cmd", help="Command to open URLs"),
    source_pane_id: str | None = typer.Option(None, "--source-pane-id", hidden=True),
    full: bool = typer.Option(False, "--full", help="Capture full scrollback with --source-pane-id"),
) -> None:
    """Scrollback pattern picker — runs inside a Zellij floating pane."""
    if "ZELLIJ" not in os.environ:
        print("termbud: must be run inside a Zellij session", file=sys.stderr)
        raise typer.Exit(1)

    if full and (from_file is not None or source_pane_id is None):
        print("termbud: --full requires --source-pane-id without --from-file", file=sys.stderr)
        raise typer.Exit(1)

    if from_file is None and source_pane_id is None:
        print("termbud: --from-file or --source-pane-id required", file=sys.stderr)
        raise typer.Exit(1)

    default_open, copy_cmd = _platform_cmds()
    open_cmd = open_cmd or default_open
    editor = _editor_cmd()

    if from_file is not None:
        try:
            scrollback = from_file.read_text()
        except (OSError, UnicodeError) as error:
            print(f"termbud: cannot read capture file {from_file}: {error}", file=sys.stderr)
            raise typer.Exit(1) from error
    else:
        assert source_pane_id is not None
        command = ["zellij", "action", "dump-screen", "-p", source_pane_id]
        if full:
            command.append("--full")
        try:
            capture = subprocess.run(command, capture_output=True, text=True, check=False)
        except OSError as error:
            print(f"termbud: cannot capture pane {source_pane_id}: {error}", file=sys.stderr)
            raise typer.Exit(1) from error
        if capture.returncode != 0:
            detail = capture.stderr.strip() or f"Zellij exited with status {capture.returncode}"
            print(f"termbud: cannot capture pane {source_pane_id}: {detail}", file=sys.stderr)
            raise typer.Exit(1)
        scrollback = capture.stdout

    if not scrollback.strip():
        raise typer.Exit(0)

    patterns = _BUILTIN_PATTERNS + _load_patterns(patterns_file or _default_patterns_file())
    matches = _extract(scrollback, patterns)

    if not matches:
        raise typer.Exit(0)

    atexit.register(lambda: _zellij("switch-mode", "normal"))
    _zellij("switch-mode", "locked")

    result = subprocess.run(
        _fzf_args(open_cmd, copy_cmd, editor),
        input=_format_lines(matches),
        text=True,
        stdout=subprocess.PIPE,
        check=False,
    )

    if result.stdout:
        parts = result.stdout.strip().split("\t")
        yank = parts[2] if len(parts) >= 3 else ""
        if yank and source_pane_id is not None:
            _zellij("write-chars", "--pane-id", source_pane_id, yank)


_ZELLIJ_MODE_KEYS: tuple[tuple[str, str], ...] = (
    ("Ctrl+p", "Pane mode (split, close, focus, float, embed)"),
    ("Ctrl+t", "Tab mode (new, close, rename, switch)"),
    ("Ctrl+n", "Resize mode"),
    ("Ctrl+h", "Move mode"),
    ("Ctrl+s", "Scroll and search mode"),
    ("Ctrl+o", "Session mode (detach, session manager)"),
    ("Ctrl+g", "Lock mode (pass all keys to terminal)"),
    ("Ctrl+q", "Quit Zellij"),
)

_CUSTOM_DOTFILES_KEYS: tuple[tuple[str, str], ...] = (
    ("Ctrl+y", "Room tab/pane switcher"),
    ("Alt+b", "Toggle Beads drawer"),
    ("Alt+B", "Pick Bead from pane scrollback"),
    ("Alt+/", "Toggle Zellij bottom status bar"),
    ("Alt+?", "Show this keybind help"),
    ("Super+t", "New tab (macOS)"),
)


def _build_keys_table(title: str, rows: tuple[tuple[str, str], ...]) -> Table:
    table = Table(
        title=title,
        title_justify="left",
        show_header=False,
        box=None,
        padding=(0, 2, 0, 0),
    )
    table.add_column("Key", style="bold cyan", no_wrap=True, min_width=9)
    table.add_column("Action")
    for key, description in rows:
        table.add_row(key, description)
    return table


def _wait_for_dismiss() -> None:
    """Wait for a single keypress (Esc, q, Enter, or any key) to dismiss."""
    if not sys.stdin.isatty():
        with contextlib.suppress(EOFError, KeyboardInterrupt, OSError):
            sys.stdin.read(1)
        return

    fd = sys.stdin.fileno()
    try:
        old_attrs = termios.tcgetattr(fd)
    except termios.error, OSError:
        with contextlib.suppress(EOFError, KeyboardInterrupt, OSError):
            sys.stdin.read(1)
        return

    try:
        tty.setcbreak(fd)
        sys.stdin.read(1)
    except KeyboardInterrupt, EOFError, OSError:
        return
    finally:
        with contextlib.suppress(termios.error, OSError):
            termios.tcsetattr(fd, termios.TCSADRAIN, old_attrs)


@app.command("keys")
def keys_cmd(
    wait: bool | None = typer.Option(
        None,
        "--wait/--no-wait",
        help="Wait for a keypress before exiting (defaults to true when interactive, false otherwise)",
    ),
) -> None:
    """Display Zellij mode-activation and custom dotfiles keybinds."""
    console = Console()
    console.print(_build_keys_table("Zellij mode activation (Ctrl)", _ZELLIJ_MODE_KEYS))
    console.print()
    console.print(_build_keys_table("Custom dotfiles keybinds", _CUSTOM_DOTFILES_KEYS))

    should_wait = (sys.stdout.isatty() and sys.stdin.isatty()) if wait is None else wait
    if should_wait:
        console.print()
        console.print("[dim]Press any key (Esc, q, Enter) to close...[/dim]", end="")
        _wait_for_dismiss()
        console.print()
