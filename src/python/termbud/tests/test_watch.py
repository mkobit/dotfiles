import json
import os
import signal
import threading
import time
import urllib.error
from email.message import Message
from io import StringIO
from pathlib import Path
from types import SimpleNamespace

import pytest
import typer
from rich.console import Console

from termbud.cli.watch import (
    _PrEtagGate,
    _resolve_tool_cmd,
    _sigusr1_wake_pipe,
    _wait_for_refresh,
    build_beads_table,
    build_prs_table,
    watch_prs,
)


def _render(renderable) -> str:
    buf = StringIO()
    console = Console(file=buf, force_terminal=False, width=120)
    console.print(renderable)
    return buf.getvalue()


def test_build_prs_table_empty():
    out = _render(build_prs_table([], "12:00:00", 120))
    assert "No open pull requests" in out
    assert "12:00:00" in out


def test_build_prs_table_rows():
    prs = [
        {
            "number": 42,
            "title": "Fix widget",
            "isDraft": False,
            "reviewDecision": "APPROVED",
            "statusCheckRollup": [{"conclusion": "SUCCESS"}],
        },
        {
            "number": 43,
            "title": "WIP feature",
            "isDraft": True,
            "reviewDecision": "CHANGES_REQUESTED",
            "statusCheckRollup": [{"conclusion": "FAILURE"}, {"conclusion": "FAILURE"}],
        },
        {
            "number": 44,
            "title": "Pending checks",
            "isDraft": False,
            "reviewDecision": "REVIEW_REQUIRED",
            "statusCheckRollup": [{"status": "IN_PROGRESS"}],
        },
    ]
    out = _render(build_prs_table(prs, "12:05:00", 120))
    assert "#42" in out
    assert "Fix widget" in out
    assert "[draft] WIP feature" in out
    assert "✗2" in out
    assert "●" in out
    assert "✓" in out
    assert "?" in out


def test_build_beads_table_empty():
    out = _render(build_beads_table([], "12:00:00", 30))
    assert "No ready issues" in out


def test_build_beads_table_rows():
    issues = [
        {"id": "bd-1", "title": "Urgent bug", "priority": 0, "issue_type": "bug"},
        {"id": "bd-2", "title": "Feature work", "priority": 1, "type": "task"},
        {"id": "bd-3", "title": "Low priority", "priority": 3},
    ]
    out = _render(build_beads_table(issues, "12:01:00", 30))
    assert "P0" in out
    assert "bd-1" in out
    assert "Urgent bug" in out
    assert "P1" in out
    assert "task" in out
    assert "P3" in out


def test_resolve_tool_cmd_direct_path(monkeypatch, tmp_path):
    monkeypatch.setattr("termbud.cli.watch.shutil.which", lambda name: f"/usr/bin/{name}" if name == "bd" else None)
    assert _resolve_tool_cmd("bd", tmp_path) == ["bd"]


def test_resolve_tool_cmd_mise_fallback(monkeypatch, tmp_path):
    def fake_which(name: str) -> str | None:
        return "/home/user/.local/bin/mise" if name == "mise" else None

    def fake_run(cmd, **kwargs):
        assert cmd == ["/home/user/.local/bin/mise", "which", "bd"]
        assert kwargs["cwd"] == tmp_path
        return SimpleNamespace(returncode=0, stdout="/mise/installs/bd\n")

    monkeypatch.setattr("termbud.cli.watch.shutil.which", fake_which)
    monkeypatch.setattr("termbud.cli.watch.subprocess.run", fake_run)
    assert _resolve_tool_cmd("bd", tmp_path) == ["/home/user/.local/bin/mise", "exec", "--", "bd"]


def test_resolve_tool_cmd_missing(monkeypatch, tmp_path):
    monkeypatch.setattr("termbud.cli.watch.shutil.which", lambda _name: None)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "no-home")
    assert _resolve_tool_cmd("bd", tmp_path) is None


def _headers(mapping: dict[str, str]) -> Message:
    msg = Message()
    for key, value in mapping.items():
        msg[key] = value
    return msg


class _FakeResponse:
    def __init__(self, headers: dict[str, str]) -> None:
        self.headers = _headers(headers)

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False


def _http_error(code: int, headers: dict[str, str] | None = None) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(
        url="https://api.github.com/repos/octo/repo/pulls",
        code=code,
        msg="err",
        hdrs=_headers(headers or {}),
        fp=None,
    )


def test_etag_gate_304_skips_and_200_refreshes():
    seen_if_none_match: list[str | None] = []
    responses = [
        _FakeResponse({"ETag": '"v1"'}),
        _http_error(304, {"ETag": '"v1"'}),
        _FakeResponse({"ETag": '"v2"'}),
        _http_error(304, {"ETag": '"v2"'}),
    ]

    def fake_opener(req, timeout):
        seen_if_none_match.append(req.get_header("If-none-match"))
        item = responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    gate = _PrEtagGate(
        "https://api.github.com/repos/octo/repo/pulls?state=open",
        lambda: "tok-1",
        opener=fake_opener,
    )
    gate.prime()
    assert gate.check_modified() is False
    assert gate.check_modified() is True
    assert gate.check_modified() is False
    assert seen_if_none_match == [None, '"v1"', '"v1"', '"v2"']


def test_etag_gate_refreshes_token_once_on_401():
    tokens = ["stale-tok", "fresh-tok"]
    auth_headers: list[str | None] = []

    def fake_opener(req, timeout):
        auth = req.get_header("Authorization")
        auth_headers.append(auth)
        if auth == "Bearer stale-tok":
            raise _http_error(401)
        raise _http_error(304, {"ETag": '"v1"'})

    gate = _PrEtagGate(
        "https://api.github.com/repos/octo/repo/pulls?state=open",
        lambda: tokens.pop(0),
        opener=fake_opener,
    )
    assert gate.check_modified() is False
    assert gate.check_modified() is False
    assert auth_headers == ["Bearer stale-tok", "Bearer fresh-tok", "Bearer fresh-tok"]
    assert tokens == []


def test_etag_gate_falls_back_on_missing_token_or_errors():
    calls = 0

    def fail_opener(_req, timeout):
        nonlocal calls
        calls += 1
        raise urllib.error.URLError("offline")

    gate_no_token = _PrEtagGate(
        "https://api.github.com/repos/octo/repo/pulls?state=open",
        lambda: None,
        opener=fail_opener,
    )
    assert gate_no_token.check_modified() is True
    assert calls == 0

    gate_offline = _PrEtagGate(
        "https://api.github.com/repos/octo/repo/pulls?state=open",
        lambda: "tok",
        opener=fail_opener,
    )
    assert gate_offline.check_modified() is True
    assert calls == 1


def _setup_watch_prs_env(
    monkeypatch,
    tmp_path: Path,
    *,
    pr_pages: list[list[dict[str, object]]],
    repo_view_ok: bool = True,
    token: str | None = "tok-1",
    api_responses: list[object] | None = None,
    triggers: list[str] | None = None,
    times: list[float] | None = None,
):
    pr_list_calls: list[list[str]] = []
    waited_intervals: list[int] = []
    api_calls: list[dict[str, str | None]] = []
    pages = list(pr_pages)
    responses = list(api_responses or [])
    trigger_queue = list(triggers or [])
    clock_values = list(times or [0.0, 120.0, 240.0, 360.0, 480.0])

    monkeypatch.setattr("termbud.cli.watch.Path.cwd", lambda: tmp_path)
    monkeypatch.setattr("termbud.cli.watch._resolve_tool_cmd", lambda _tool, _cwd: ["gh"])
    monkeypatch.setattr("termbud.cli.watch._has_github_remote", lambda _cwd: True)
    monkeypatch.setattr("termbud.cli.watch._git_common_dir", lambda _cwd: None)

    def fake_run(cmd, **_kwargs):
        if cmd[:3] == ["gh", "repo", "view"]:
            if not repo_view_ok:
                return SimpleNamespace(returncode=1, stdout="", stderr="no repo")
            return SimpleNamespace(
                returncode=0,
                stdout=json.dumps({"nameWithOwner": "octo/repo", "url": "https://github.com/octo/repo"}),
                stderr="",
            )
        if cmd[:3] == ["gh", "auth", "token"]:
            if token is None:
                return SimpleNamespace(returncode=1, stdout="", stderr="not logged in")
            return SimpleNamespace(returncode=0, stdout=f"{token}\n", stderr="")
        if cmd[:3] == ["gh", "pr", "list"]:
            pr_list_calls.append(list(cmd))
            payload = pages.pop(0) if len(pages) > 1 else pages[0]
            return SimpleNamespace(returncode=0, stdout=json.dumps(payload), stderr="")
        raise AssertionError(f"Unexpected subprocess command: {cmd}")

    def fake_urlopen(req, timeout=10):
        api_calls.append(
            {
                "url": req.full_url,
                "if_none_match": req.get_header("If-none-match"),
                "authorization": req.get_header("Authorization"),
            }
        )
        item = responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def fake_wait(interval, **_kwargs):
        waited_intervals.append(interval)
        if not trigger_queue:
            raise KeyboardInterrupt
        return trigger_queue.pop(0)

    def fake_monotonic():
        return clock_values.pop(0) if len(clock_values) > 1 else clock_values[0]

    monkeypatch.setattr("termbud.cli.watch.subprocess.run", fake_run)
    monkeypatch.setattr("termbud.cli.watch.urllib.request.urlopen", fake_urlopen)
    monkeypatch.setattr("termbud.cli.watch._wait_for_refresh", fake_wait)
    monkeypatch.setattr("termbud.cli.watch.time.monotonic", fake_monotonic)

    return pr_list_calls, waited_intervals, api_calls


def test_watch_prs_etag_304_skips_gh_pr_list_and_200_refreshes(monkeypatch, tmp_path):
    pr_list_calls, waited_intervals, api_calls = _setup_watch_prs_env(
        monkeypatch,
        tmp_path,
        pr_pages=[
            [{"number": 1, "title": "Initial", "isDraft": False, "statusCheckRollup": [{"conclusion": "SUCCESS"}]}],
            [{"number": 2, "title": "Updated", "isDraft": False, "statusCheckRollup": [{"conclusion": "SUCCESS"}]}],
        ],
        api_responses=[
            _FakeResponse({"ETag": '"e1"'}),
            _http_error(304, {"ETag": '"e1"'}),
            _FakeResponse({"ETag": '"e2"'}),
            _http_error(304, {"ETag": '"e2"'}),
        ],
        triggers=["timeout", "timeout", "timeout"],
        times=[0.0, 120.0, 240.0, 360.0],
    )

    with pytest.raises(typer.Exit) as exc:
        watch_prs(interval=120)
    assert exc.value.exit_code == 0
    # Tick 0 (startup) + Tick 2 (200 OK); Tick 1 and Tick 3 were skipped via 304.
    assert len(pr_list_calls) == 2
    assert waited_intervals == [120, 120, 120, 120]
    assert [c["if_none_match"] for c in api_calls] == [None, '"e1"', '"e1"', '"e2"']


def test_watch_prs_periodic_full_sync_after_five_minutes(monkeypatch, tmp_path):
    pr_list_calls, _waited, _api_calls = _setup_watch_prs_env(
        monkeypatch,
        tmp_path,
        pr_pages=[[{"number": 1, "title": "Stable", "isDraft": False, "statusCheckRollup": []}]],
        api_responses=[
            _FakeResponse({"ETag": '"e1"'}),
            _http_error(304, {"ETag": '"e1"'}),
            _FakeResponse({"ETag": '"e1"'}),
        ],
        triggers=["timeout", "timeout"],
        times=[0.0, 120.0, 305.0],
    )

    with pytest.raises(typer.Exit):
        watch_prs(interval=120)
    # Startup (t=0) + periodic full sync (t=305 >= 300); t=120 skipped on 304.
    assert len(pr_list_calls) == 2


def test_watch_prs_pending_ci_fast_polls_then_backs_off(monkeypatch, tmp_path):
    pr_list_calls, waited_intervals, api_calls = _setup_watch_prs_env(
        monkeypatch,
        tmp_path,
        pr_pages=[
            [{"number": 5, "title": "Running CI", "isDraft": False, "statusCheckRollup": [{"status": "IN_PROGRESS"}]}],
            [{"number": 5, "title": "Running CI", "isDraft": False, "statusCheckRollup": [{"conclusion": "SUCCESS"}]}],
        ],
        api_responses=[
            _FakeResponse({"ETag": '"e1"'}),
            _http_error(304, {"ETag": '"e1"'}),
        ],
        triggers=["timeout", "timeout"],
        times=[0.0, 25.0, 145.0],
    )

    with pytest.raises(typer.Exit):
        watch_prs(interval=120)
    # Tick 0 (startup) -> fast poll 25s -> Tick 1 (pending CI bypasses ETag) -> backs off to 120s -> Tick 2 (304 skips).
    assert len(pr_list_calls) == 2
    assert waited_intervals == [25, 120, 120]
    assert len(api_calls) == 2


def test_watch_prs_falls_back_when_repo_unavailable(monkeypatch, tmp_path):
    pr_list_calls, waited_intervals, api_calls = _setup_watch_prs_env(
        monkeypatch,
        tmp_path,
        pr_pages=[[{"number": 9, "title": "Fallback PR", "isDraft": False, "statusCheckRollup": []}]],
        repo_view_ok=False,
        triggers=["timeout"],
        times=[0.0, 120.0],
    )

    with pytest.raises(typer.Exit):
        watch_prs(interval=120)
    assert len(pr_list_calls) == 2
    assert api_calls == []
    assert waited_intervals == [120, 120]


@pytest.mark.parametrize("local_trigger", ["stdin", "signal", "git"])
def test_watch_prs_local_triggers_bypass_etag_304(monkeypatch, tmp_path, local_trigger):
    pr_list_calls, _waited, _api_calls = _setup_watch_prs_env(
        monkeypatch,
        tmp_path,
        pr_pages=[[{"number": 1, "title": "Local push", "isDraft": False, "statusCheckRollup": []}]],
        api_responses=[
            _FakeResponse({"ETag": '"e1"'}),
            _FakeResponse({"ETag": '"e1"'}),
        ],
        triggers=[local_trigger],
        times=[0.0, 10.0],
    )

    with pytest.raises(typer.Exit):
        watch_prs(interval=120)
    assert len(pr_list_calls) == 2


@pytest.mark.skipif(not hasattr(signal, "SIGUSR1"), reason="SIGUSR1 unavailable on this platform")
def test_wait_for_refresh_wakes_on_sigusr1(monkeypatch):
    monkeypatch.setattr("termbud.cli.watch.sys.stdin.isatty", lambda: False)

    def send_signal():
        time.sleep(0.05)
        os.kill(os.getpid(), signal.SIGUSR1)

    thread = threading.Thread(target=send_signal, daemon=True)
    with _sigusr1_wake_pipe() as wake_fd:
        assert wake_fd is not None
        start = time.monotonic()
        thread.start()
        reason = _wait_for_refresh(5, wake_fd=wake_fd)
        elapsed = time.monotonic() - start
    thread.join(timeout=1.0)
    assert reason == "signal"
    assert elapsed < 1.0


def test_wait_for_refresh_wakes_on_git_remotes_mtime_change(monkeypatch, tmp_path):
    monkeypatch.setattr("termbud.cli.watch.sys.stdin.isatty", lambda: False)
    remotes_dir = tmp_path / "refs" / "remotes" / "origin"
    remotes_dir.mkdir(parents=True)
    (remotes_dir / "main").write_text("0000000\n")

    def simulate_git_push():
        time.sleep(0.05)
        (remotes_dir / "feat-branch").write_text("1111111\n")

    thread = threading.Thread(target=simulate_git_push, daemon=True)
    start = time.monotonic()
    thread.start()
    reason = _wait_for_refresh(5, git_dir=tmp_path, poll_step=0.05)
    elapsed = time.monotonic() - start
    thread.join(timeout=1.0)
    assert reason == "git"
    assert elapsed < 1.0


def test_wait_for_refresh_wakes_on_stdin_enter(monkeypatch):
    r_fd, w_fd = os.pipe()
    reader = os.fdopen(r_fd, "r")
    try:
        monkeypatch.setattr("termbud.cli.watch.sys.stdin", reader)
        monkeypatch.setattr(reader, "isatty", lambda: True)
        os.write(w_fd, b"\n")
        assert _wait_for_refresh(5) == "stdin"
    finally:
        os.close(w_fd)
        reader.close()
