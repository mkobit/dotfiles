from __future__ import annotations

import argparse
import contextlib
import fcntl
import json
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from termbud.beads import extract_bead_ids, find_beads_root, get_project_id, resolve_prefix

_MAX_TRANSCRIPT_READ_BYTES = 512 * 1024
_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9_.-]+")


def state_dir() -> Path:
    """Return the XDG state directory for Beads mention feeds."""
    xdg_state = os.environ.get("XDG_STATE_HOME", "").strip()
    base = Path(xdg_state) if xdg_state else Path.home() / ".local" / "state"
    return base / "termbud" / "beads"


def runtime_dir() -> Path:
    """Return the runtime directory for fzf `--listen` Unix sockets."""
    xdg_runtime = os.environ.get("XDG_RUNTIME_DIR", "").strip()
    if xdg_runtime:
        return Path(xdg_runtime) / "termbud"
    return Path(tempfile.gettempdir()) / f"termbud-{os.getuid()}"


def _safe_token(value: str) -> str:
    cleaned = _SAFE_NAME_RE.sub("_", value.strip())
    return cleaned or "default"


def mentions_path(project_id: str, *, base_state_dir: Path | None = None) -> Path:
    """Return the append-only NDJSON mentions path for `project_id`."""
    root = base_state_dir if base_state_dir is not None else state_dir()
    return root / f"{_safe_token(project_id)}.jsonl"


def offsets_path(*, base_state_dir: Path | None = None) -> Path:
    """Return the transcript byte-offset tracking file path."""
    root = base_state_dir if base_state_dir is not None else state_dir()
    return root / "transcript-offsets.json"


def socket_path(
    session_name: str,
    project_id: str,
    *,
    base_runtime_dir: Path | None = None,
) -> Path:
    """Return the deterministic Unix socket path for a Zellij session + Beads repo."""
    root = base_runtime_dir if base_runtime_dir is not None else runtime_dir()
    return root / f"beads-{_safe_token(session_name)}-{_safe_token(project_id)}.sock"


def owners_path(sock: Path) -> Path:
    """Return the owner-PID sidecar path paired with `sock`."""
    return sock.with_suffix(".owners.json")


def lock_path(sock: Path) -> Path:
    """Return the spawn lockfile path paired with `sock`."""
    return sock.with_suffix(".lock")


def is_pid_alive(pid: int) -> bool:
    """Return True if process `pid` currently exists."""
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _read_owners_raw(path: Path) -> list[int]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError, UnicodeError, json.JSONDecodeError:
        return []
    if not isinstance(data, list):
        return []
    return [item for item in data if isinstance(item, int) and item > 0]


def _write_json_atomic(path: Path, payload: Any) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(f"{path.suffix}.tmp.{os.getpid()}")
        tmp.write_text(json.dumps(payload), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        return


def active_owners(sock: Path) -> list[int]:
    """Return currently live owner PIDs registered for `sock`."""
    return [pid for pid in dict.fromkeys(_read_owners_raw(owners_path(sock))) if is_pid_alive(pid)]


def register_owner(sock: Path, pid: int) -> list[int]:
    """Register `pid` as an active owner for `sock` and prune dead PIDs."""
    live = active_owners(sock)
    if pid > 0 and pid not in live:
        live.append(pid)
    _write_json_atomic(owners_path(sock), live)
    return live


def unregister_owner(sock: Path, pid: int) -> list[int]:
    """Remove `pid` from `sock`'s active owners and return remaining live PIDs."""
    remaining = [existing for existing in active_owners(sock) if existing != pid]
    if remaining:
        _write_json_atomic(owners_path(sock), remaining)
    else:
        with contextlib.suppress(OSError):
            owners_path(sock).unlink()
    return remaining


def append_mentions(
    project_id: str,
    records: Sequence[Mapping[str, Any]],
    *,
    base_state_dir: Path | None = None,
) -> None:
    """Atomically append NDJSON mention records for `project_id`."""
    if not records:
        return
    path = mentions_path(project_id, base_state_dir=base_state_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = "".join(json.dumps(record, separators=(",", ":")) + "\n" for record in records).encode("utf-8")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        os.write(fd, payload)
    finally:
        os.close(fd)


def load_mentions(
    project_id: str,
    *,
    session_name: str | None = None,
    max_entries: int = 200,
    base_state_dir: Path | None = None,
) -> list[dict[str, Any]]:
    """Load deduplicated recent Bead mention records ordered newest-first."""
    path = mentions_path(project_id, base_state_dir=base_state_dir)
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError, UnicodeError:
        return []

    latest_by_id: dict[str, dict[str, Any]] = {}
    for line in lines:
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(rec, dict):
            continue
        issue_id = rec.get("id")
        if not isinstance(issue_id, str) or not issue_id:
            continue
        if session_name is not None and rec.get("zellij_session") != session_name:
            continue
        prev = latest_by_id.get(issue_id)
        ts = rec.get("ts")
        prev_ts = prev.get("ts") if prev is not None else None
        if prev is None or (isinstance(ts, (int, float)) and (not isinstance(prev_ts, (int, float)) or ts >= prev_ts)):
            latest_by_id[issue_id] = rec

    ordered = sorted(
        latest_by_id.values(),
        key=lambda item: float(item["ts"]) if isinstance(item.get("ts"), (int, float)) else 0.0,
        reverse=True,
    )
    return ordered[:max_entries]


def send_fzf_action(sock: Path, action: str, *, timeout: float = 0.05) -> bool:
    """Send a single action string to an `fzf --listen=<sock>` Unix domain socket."""
    body = action.encode("utf-8")
    request = (
        b"POST / HTTP/1.1\r\n"
        b"Host: localhost\r\n"
        b"Content-Type: text/plain\r\n"
        + f"Content-Length: {len(body)}\r\n".encode("ascii")
        + b"Connection: close\r\n\r\n"
        + body
    )
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(timeout)
            client.connect(str(sock))
            client.sendall(request)
            response = client.recv(64)
    except OSError:
        return False
    return response.startswith(b"HTTP/1.")


def _payload_cwd(payload: Mapping[str, Any]) -> Path:
    cwd = payload.get("cwd")
    if isinstance(cwd, str) and cwd.strip():
        return Path(cwd)
    workspaces = payload.get("workspacePaths")
    if isinstance(workspaces, list) and workspaces and isinstance(workspaces[0], str) and workspaces[0].strip():
        return Path(workspaces[0])
    return Path.cwd()


def _stringify_field(value: Any) -> str:
    if isinstance(value, str):
        return value
    if value is None:
        return ""
    try:
        return json.dumps(value, ensure_ascii=False)
    except TypeError, ValueError:
        return str(value)


def _read_transcript_delta(transcript: Path, *, base_state_dir: Path | None = None) -> str:
    try:
        size = transcript.stat().st_size
    except OSError:
        return ""

    store_path = offsets_path(base_state_dir=base_state_dir)
    try:
        offsets = json.loads(store_path.read_text(encoding="utf-8"))
        if not isinstance(offsets, dict):
            offsets = {}
    except OSError, UnicodeError, json.JSONDecodeError:
        offsets = {}

    key = str(transcript.resolve())
    prev_offset = offsets.get(key, 0)
    if not isinstance(prev_offset, int) or prev_offset < 0 or prev_offset > size:
        prev_offset = 0

    start = max(prev_offset, size - _MAX_TRANSCRIPT_READ_BYTES)
    try:
        with transcript.open("rb") as handle:
            handle.seek(start)
            chunk = handle.read(size - start)
    except OSError:
        return ""

    offsets[key] = size
    _write_json_atomic(store_path, offsets)
    return chunk.decode("utf-8", errors="replace")


def extract_payload_mentions(
    payload: Mapping[str, Any],
    prefix: str,
    *,
    base_state_dir: Path | None = None,
) -> list[tuple[str, str]]:
    """Extract unique `(issue_id, source)` pairs from a hook payload."""
    event = str(payload.get("hook_event_name") or payload.get("hookEventName") or payload.get("event") or "")
    sources: list[tuple[str, str]] = [
        ("prompt", _stringify_field(payload.get("prompt"))),
        ("prompt", _stringify_field(payload.get("lastUserInput"))),
        ("tool", _stringify_field(payload.get("tool_input"))),
        ("tool", _stringify_field(payload.get("tool_output"))),
        ("tool", _stringify_field(payload.get("tool_response"))),
        ("tool", _stringify_field(payload.get("toolCall"))),
        ("assistant", _stringify_field(payload.get("last_assistant_message"))),
        ("assistant", _stringify_field(payload.get("message"))),
        ("assistant", _stringify_field(payload.get("content"))),
    ]

    transcript_raw = payload.get("transcript_path") or payload.get("transcriptPath")
    if (
        isinstance(transcript_raw, str)
        and transcript_raw.strip()
        and event.lower() in {"stop", "turn_end", "postinvocation"}
    ):
        delta = _read_transcript_delta(Path(transcript_raw), base_state_dir=base_state_dir)
        if delta:
            sources.append(("assistant", delta))

    seen: set[str] = set()
    results: list[tuple[str, str]] = []
    for source, text in sources:
        if not text:
            continue
        for issue_id in extract_bead_ids(text, prefix):
            if issue_id not in seen:
                seen.add(issue_id)
                results.append((issue_id, source))
    return results


def _resolve_termbud_bin() -> str:
    candidate = Path.home() / ".local" / "bin" / "dotfiles" / "termbud"
    if candidate.is_file() and os.access(candidate, os.X_OK):
        return str(candidate)
    return shutil.which("termbud") or "termbud"


def _spawn_floating_browser(
    repo_root: Path,
    sock: Path,
    owner_pid: int,
) -> None:
    termbud_bin = _resolve_termbud_bin()
    cmd = [
        "zellij",
        "action",
        "new-pane",
        "--floating",
        "--no-focus",
        "--close-on-exit",
        "--name",
        "Beads",
        "--cwd",
        str(repo_root),
        "--",
        termbud_bin,
        "beads",
        "browse",
        "--listen",
        str(sock),
        "--cwd",
        str(repo_root),
        "--owner-pid",
        str(owner_pid),
        "--auto-opened",
    ]
    with contextlib.suppress(OSError):
        subprocess.Popen(
            cmd,
            cwd=repo_root,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )


def _reload_action_for(repo_root: Path, scope_file: Path) -> str:
    termbud_bin = shlex.quote(_resolve_termbud_bin())
    return f"reload({termbud_bin} beads _list --cwd {shlex.quote(str(repo_root))} --scope-file {shlex.quote(str(scope_file))})"


def notify_or_open_browser(
    repo_root: Path,
    project_id: str,
    owner_pid: int,
    *,
    session_name: str,
    base_runtime_dir: Path | None = None,
) -> bool:
    """Reload an existing floating Beads browser or auto-open a new unfocused one.

    Returns True if an existing browser was reloaded, False if a new one was spawned
    or spawn was skipped due to lock contention.
    """
    sock = socket_path(session_name, project_id, base_runtime_dir=base_runtime_dir)
    sock.parent.mkdir(parents=True, exist_ok=True)
    register_owner(sock, owner_pid)
    scope_file = sock.with_suffix(".scope")
    reload_action = _reload_action_for(repo_root, scope_file)

    if send_fzf_action(sock, reload_action):
        return True

    lpath = lock_path(sock)
    with lpath.open("a+", encoding="utf-8") as lock_file:
        try:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False

        if send_fzf_action(sock, reload_action):
            return True

        with contextlib.suppress(OSError):
            sock.unlink()

        _spawn_floating_browser(repo_root, sock, owner_pid)
        return False


def handle_hook(
    payload: Mapping[str, Any],
    *,
    agent: str,
    close: bool = False,
    owner_pid: int | None = None,
    base_state_dir: Path | None = None,
    base_runtime_dir: Path | None = None,
) -> list[str]:
    """Process a single AI agent hook payload and return extracted Bead IDs."""
    cwd = _payload_cwd(payload)
    repo_root = find_beads_root(cwd)
    if repo_root is None:
        return []

    project_id = get_project_id(repo_root)
    zellij_active = bool(os.environ.get("ZELLIJ"))
    session_name = os.environ.get("ZELLIJ_SESSION_NAME", "").strip() or "default"
    pane_id = os.environ.get("ZELLIJ_PANE_ID", "").strip()
    effective_owner = owner_pid if owner_pid is not None else os.getppid()

    if close:
        if zellij_active:
            sock = socket_path(session_name, project_id, base_runtime_dir=base_runtime_dir)
            remaining = unregister_owner(sock, effective_owner)
            if not remaining:
                send_fzf_action(sock, "abort")
        return []

    prefix = resolve_prefix(root=repo_root, allow_bd_cli=False)
    if prefix is None:
        return []

    mentions = extract_payload_mentions(payload, prefix, base_state_dir=base_state_dir)
    if not mentions:
        return []

    now = time.time()
    records = [
        {
            "ts": now,
            "id": issue_id,
            "agent": agent,
            "source": source,
            "zellij_session": session_name if zellij_active else "",
            "pane_id": pane_id,
        }
        for issue_id, source in mentions
    ]
    append_mentions(project_id, records, base_state_dir=base_state_dir)

    if zellij_active:
        notify_or_open_browser(
            repo_root,
            project_id,
            effective_owner,
            session_name=session_name,
            base_runtime_dir=base_runtime_dir,
        )

    return [issue_id for issue_id, _source in mentions]


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="termbud-beads-hook", description="Fast passive Beads ID collector hook")
    parser.add_argument("--agent", choices=("claude", "agy", "codex", "pi"), required=True)
    parser.add_argument(
        "--close", action="store_true", help="Unregister agent owner and close floating browser if idle"
    )
    parser.add_argument("--owner-pid", type=int, default=None, help="Explicit owner PID (defaults to parent PID)")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point for AI agent lifecycle hooks."""
    args = _parse_args(argv)
    with contextlib.suppress(Exception):
        raw_stdin = sys.stdin.read() if not sys.stdin.isatty() else ""
        payload = json.loads(raw_stdin) if raw_stdin.strip() else {}
        if not isinstance(payload, dict):
            payload = {}
        handle_hook(payload, agent=args.agent, close=args.close, owner_pid=args.owner_pid)

    if args.agent == "agy":
        print("{}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
