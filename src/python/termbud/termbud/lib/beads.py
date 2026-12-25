from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

_ANSI_ESCAPE = re.compile(r"\x1b(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")
_CONFIG_PREFIX_RE = re.compile(r"^(?:issue-prefix|issue_prefix)\s*:\s*(.*)$")
_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9_.-]+")


def default_prefix_cache_path() -> Path:
    """Return the default XDG cache file path for resolved Beads prefixes."""
    xdg_cache = os.environ.get("XDG_CACHE_HOME", "").strip()
    base = Path(xdg_cache) if xdg_cache else Path.home() / ".cache"
    return base / "termbud" / "beads-prefixes.json"


def state_dir() -> Path:
    """Return the XDG state directory for Beads mention feeds (`$XDG_STATE_HOME/termbud/beads`)."""
    xdg_state = os.environ.get("XDG_STATE_HOME", "").strip()
    base = Path(xdg_state) if xdg_state else Path.home() / ".local" / "state"
    return base / "termbud" / "beads"


def safe_token(value: str) -> str:
    """Sanitize a string into a safe filename token."""
    cleaned = _SAFE_NAME_RE.sub("_", value.strip())
    return cleaned or "default"


def mentions_path(project_id: str, *, base_state_dir: Path | None = None) -> Path:
    """Return the append-only NDJSON mentions path for `project_id`."""
    root = base_state_dir if base_state_dir is not None else state_dir()
    return root / f"{safe_token(project_id)}.jsonl"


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


def resolve_bd_cmd(cwd: Path) -> list[str] | None:
    """Resolve the `bd` CLI directly from PATH or via mise."""
    if shutil.which("bd") is not None:
        return ["bd"]

    mise_path = shutil.which("mise")
    if mise_path is None:
        candidate = Path.home() / ".local" / "bin" / "mise"
        if candidate.is_file() and os.access(candidate, os.X_OK):
            mise_path = str(candidate)

    if mise_path is None:
        return None

    probe = subprocess.run(
        [mise_path, "which", "bd"],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )
    if probe.returncode == 0:
        return [mise_path, "exec", "--", "bd"]
    return None


def find_beads_root(cwd: Path | str | None = None) -> Path | None:
    """Find the repository root containing `.beads/` for `cwd`, supporting git worktrees."""
    start = Path(cwd).resolve() if cwd is not None else Path.cwd().resolve()
    if start.is_file():
        start = start.parent

    for candidate in (start, *start.parents):
        if (candidate / ".beads").is_dir():
            return candidate

    try:
        res = subprocess.run(
            ["git", "rev-parse", "--git-common-dir"],
            cwd=start,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return None

    if res.returncode != 0 or not res.stdout.strip():
        return None

    common_dir = Path(res.stdout.strip())
    common_dir = common_dir.resolve() if common_dir.is_absolute() else (start / common_dir).resolve()

    common_root = common_dir.parent
    if (common_root / ".beads").is_dir():
        return common_root
    return None


def read_beads_metadata(root: Path) -> Mapping[str, Any]:
    """Read `.beads/metadata.json` from `root`, returning an empty mapping if unavailable."""
    metadata_path = root / ".beads" / "metadata.json"
    try:
        raw = json.loads(metadata_path.read_text(encoding="utf-8"))
    except OSError, UnicodeError, json.JSONDecodeError:
        return {}
    return raw if isinstance(raw, dict) else {}


def get_project_id(root: Path) -> str:
    """Return the stable project identifier for `root` (from metadata or hashed path)."""
    metadata = read_beads_metadata(root)
    project_id = metadata.get("project_id")
    if isinstance(project_id, str) and project_id.strip():
        return project_id.strip()
    return hashlib.sha256(str(root.resolve()).encode("utf-8")).hexdigest()[:16]


def _strip_yaml_scalar(raw: str) -> str:
    value = raw.strip()
    if not value:
        return ""
    if value[0] in {"'", '"'} and len(value) >= 2:
        quote = value[0]
        end = value.find(quote, 1)
        if end != -1:
            return value[1:end].strip()
    comment_idx = value.find(" #")
    if comment_idx != -1:
        value = value[:comment_idx].strip()
    elif value.startswith("#"):
        return ""
    return value.strip("'\" ")


def read_config_prefix(root: Path) -> str | None:
    """Read `issue-prefix` or `issue_prefix` from `.beads/config.yaml` if uncommented."""
    config_path = root / ".beads" / "config.yaml"
    try:
        content = config_path.read_text(encoding="utf-8")
    except OSError, UnicodeError:
        return None

    for line in content.splitlines():
        if not line or line[0].isspace() or line.lstrip().startswith("#"):
            continue
        match = _CONFIG_PREFIX_RE.match(line)
        if match is None:
            continue
        value = _strip_yaml_scalar(match.group(1))
        if value:
            return value
    return None


def _beads_mtime_fingerprint(root: Path) -> list[int | None]:
    beads_dir = root / ".beads"
    result: list[int | None] = []
    for name in ("config.yaml", "metadata.json"):
        path = beads_dir / name
        try:
            result.append(path.stat().st_mtime_ns)
        except OSError:
            result.append(None)
    return result


def _load_prefix_cache(cache_path: Path) -> dict[str, dict[str, Any]]:
    try:
        data = json.loads(cache_path.read_text(encoding="utf-8"))
    except OSError, UnicodeError, json.JSONDecodeError:
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: v for k, v in data.items() if isinstance(k, str) and isinstance(v, dict)}


def _save_prefix_cache(cache_path: Path, cache: Mapping[str, Mapping[str, Any]]) -> None:
    try:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = cache_path.with_suffix(f".tmp.{os.getpid()}")
        tmp_path.write_text(json.dumps(cache, sort_keys=True, indent=2) + "\n", encoding="utf-8")
        tmp_path.replace(cache_path)
    except OSError:
        return


def _query_bd_prefix(root: Path) -> str | None:
    bd_cmd = resolve_bd_cmd(root)
    if bd_cmd is None:
        return None
    try:
        res = subprocess.run(
            [*bd_cmd, "-C", str(root), "config", "get", "issue_prefix"],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return None
    if res.returncode != 0:
        return None
    lines = [line.strip() for line in res.stdout.splitlines() if line.strip()]
    if len(lines) != 1:
        return None
    return lines[0]


def resolve_prefix(
    cwd: Path | str | None = None,
    *,
    root: Path | None = None,
    cache_path: Path | None = None,
    allow_bd_cli: bool = True,
) -> str | None:
    """Resolve the Beads issue prefix for `cwd` or `root` with mtime-keyed caching.

    Resolution order:
    1. `BEADS_ISSUE_PREFIX` environment variable.
    2. `.beads/config.yaml` (`issue-prefix` or `issue_prefix`).
    3. Cached result in `$XDG_CACHE_HOME/termbud/beads-prefixes.json`.
    4. `bd -C <root> config get issue_prefix` (when `allow_bd_cli` is True).
    5. `.beads/metadata.json` (`dolt_database`) fallback.
    """
    repo_root = root.resolve() if root is not None else find_beads_root(cwd)
    if repo_root is None:
        return None

    env_prefix = os.environ.get("BEADS_ISSUE_PREFIX", "").strip()
    if env_prefix:
        return env_prefix

    config_prefix = read_config_prefix(repo_root)
    if config_prefix is not None:
        return config_prefix

    resolved_cache_path = cache_path if cache_path is not None else default_prefix_cache_path()
    fingerprint = _beads_mtime_fingerprint(repo_root)
    cache_key = str(repo_root)
    cache = _load_prefix_cache(resolved_cache_path)
    cached_entry = cache.get(cache_key)
    if (
        cached_entry is not None
        and cached_entry.get("mtimes") == fingerprint
        and isinstance(cached_entry.get("prefix"), str)
        and cached_entry["prefix"]
    ):
        return cached_entry["prefix"]

    prefix = _query_bd_prefix(repo_root) if allow_bd_cli else None
    if prefix is None:
        dolt_db = read_beads_metadata(repo_root).get("dolt_database")
        if isinstance(dolt_db, str) and dolt_db.strip():
            prefix = dolt_db.strip()

    if prefix is not None:
        cache[cache_key] = {"prefix": prefix, "mtimes": fingerprint}
        _save_prefix_cache(resolved_cache_path, cache)
        return prefix

    return None


def build_bead_id_pattern(prefix: str) -> re.Pattern[str]:
    """Compile a boundary-guarded regex matching Bead IDs for `prefix`."""
    if not prefix:
        msg = "Beads prefix must be non-empty"
        raise ValueError(msg)
    escaped = re.escape(prefix)
    return re.compile(rf"(?<![A-Za-z0-9_./-])({escaped}-[a-z0-9]{{2,8}}(?:\.[0-9]+)*)(?![A-Za-z0-9_-]|\.[A-Za-z])")


def extract_bead_ids(text: str, prefix: str) -> list[str]:
    """Extract unique repo-scoped Bead IDs from `text` in first-seen order."""
    if not text or not prefix:
        return []
    cleaned = _ANSI_ESCAPE.sub("", text)
    pattern = build_bead_id_pattern(prefix)
    return list(dict.fromkeys(match.group(1) for match in pattern.finditer(cleaned)))


def extract_recent_bead_ids(text: str, prefix: str) -> list[str]:
    """Extract unique repo-scoped Bead IDs from `text` in reverse-recency order."""
    if not text or not prefix:
        return []
    cleaned = _ANSI_ESCAPE.sub("", text)
    pattern = build_bead_id_pattern(prefix)
    seen: dict[str, None] = {}
    for match in pattern.finditer(cleaned):
        issue_id = match.group(1)
        seen.pop(issue_id, None)
        seen[issue_id] = None
    return list(reversed(seen))
