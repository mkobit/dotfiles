from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from termbud.lib.beads import (
    build_bead_id_pattern,
    extract_bead_ids,
    find_beads_root,
    get_project_id,
    read_config_prefix,
    resolve_prefix,
)
from termbud.main import app

runner = CliRunner()


def test_beads_module_has_no_typer_or_rich_imports():
    repo_src = Path(__file__).resolve().parents[1]
    env = {**os.environ, "PYTHONPATH": str(repo_src)}
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys, termbud.lib.beads; assert 'typer' not in sys.modules and 'rich' not in sys.modules",
        ],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr


def test_find_beads_root_walks_up_from_nested_dir_and_file(tmp_path: Path):
    repo = tmp_path / "repo"
    (repo / ".beads").mkdir(parents=True)
    nested = repo / "src" / "pkg"
    nested.mkdir(parents=True)
    file_path = nested / "mod.py"
    file_path.write_text("", encoding="utf-8")

    assert find_beads_root(repo) == repo.resolve()
    assert find_beads_root(nested) == repo.resolve()
    assert find_beads_root(file_path) == repo.resolve()


def test_find_beads_root_worktree_fallback(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    main_repo = tmp_path / "main-repo"
    (main_repo / ".beads").mkdir(parents=True)
    (main_repo / ".git").mkdir()
    wt_dir = tmp_path / "wt" / "sub"
    wt_dir.mkdir(parents=True)

    def fake_run(cmd, **kwargs):
        assert cmd == ["git", "rev-parse", "--git-common-dir"]
        assert kwargs["cwd"] == wt_dir.resolve()
        return SimpleNamespace(returncode=0, stdout=str(main_repo / ".git") + "\n")

    monkeypatch.setattr("termbud.lib.beads.subprocess.run", fake_run)
    assert find_beads_root(wt_dir) == main_repo.resolve()


def test_find_beads_root_returns_none_outside_beads_repo(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    isolated = tmp_path / "plain"
    isolated.mkdir()
    monkeypatch.setattr(
        "termbud.lib.beads.subprocess.run",
        lambda *_args, **_kwargs: SimpleNamespace(returncode=128, stdout=""),
    )
    assert find_beads_root(isolated) is None


def test_get_project_id_reads_metadata_and_falls_back(tmp_path: Path):
    repo = tmp_path / "repo"
    (repo / ".beads").mkdir(parents=True)
    fallback_id = get_project_id(repo)
    assert len(fallback_id) == 16
    assert fallback_id == get_project_id(repo)

    (repo / ".beads" / "metadata.json").write_text(
        json.dumps({"project_id": "5709c40d-ae82-4cc8-af5b-7f2898ee6a1f"}),
        encoding="utf-8",
    )
    assert get_project_id(repo) == "5709c40d-ae82-4cc8-af5b-7f2898ee6a1f"


@pytest.mark.parametrize(
    ("yaml_text", "expected"),
    [
        ('# issue-prefix: "ignored"\n', None),
        ('issue-prefix: "dotfiles"\n', "dotfiles"),
        ("issue_prefix: 'myproj' # trailing comment\n", "myproj"),
        ("issue-prefix: alpha # inline note\n", "alpha"),
        ('  issue-prefix: "nested-ignored"\n', None),
        ('issue-prefix: ""\n', None),
    ],
)
def test_read_config_prefix(tmp_path: Path, yaml_text: str, expected: str | None):
    repo = tmp_path / "repo"
    (repo / ".beads").mkdir(parents=True)
    (repo / ".beads" / "config.yaml").write_text(yaml_text, encoding="utf-8")
    assert read_config_prefix(repo) == expected


def test_resolve_prefix_env_overrides_config(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    repo = tmp_path / "repo"
    (repo / ".beads").mkdir(parents=True)
    (repo / ".beads" / "config.yaml").write_text('issue-prefix: "fromfile"\n', encoding="utf-8")
    monkeypatch.setenv("BEADS_ISSUE_PREFIX", "fromenv")
    assert resolve_prefix(root=repo, cache_path=tmp_path / "cache.json") == "fromenv"


def test_resolve_prefix_caches_bd_query_and_invalidates_on_mtime(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.delenv("BEADS_ISSUE_PREFIX", raising=False)
    repo = tmp_path / "repo"
    (repo / ".beads").mkdir(parents=True)
    meta = repo / ".beads" / "metadata.json"
    meta.write_text(json.dumps({"dolt_database": "fallback_db"}), encoding="utf-8")
    cache_file = tmp_path / "cache" / "beads-prefixes.json"

    calls = 0

    def fake_run(cmd, **kwargs):
        nonlocal calls
        calls += 1
        assert cmd == ["bd", "-C", str(repo.resolve()), "config", "get", "issue_prefix"]
        return SimpleNamespace(returncode=0, stdout="dotfiles\n")

    monkeypatch.setattr("termbud.lib.beads.shutil.which", lambda name: "/usr/bin/bd" if name == "bd" else None)
    monkeypatch.setattr("termbud.lib.beads.subprocess.run", fake_run)

    assert resolve_prefix(root=repo, cache_path=cache_file) == "dotfiles"
    assert calls == 1
    assert cache_file.is_file()

    # Second call should be served from cache without invoking bd.
    assert resolve_prefix(root=repo, cache_path=cache_file) == "dotfiles"
    assert calls == 1

    # Bumping metadata.json mtime invalidates the cache.
    st = meta.stat()
    os.utime(meta, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000))
    assert resolve_prefix(root=repo, cache_path=cache_file) == "dotfiles"
    assert calls == 2


def test_resolve_prefix_falls_back_to_metadata_dolt_database(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.delenv("BEADS_ISSUE_PREFIX", raising=False)
    repo = tmp_path / "repo"
    (repo / ".beads").mkdir(parents=True)
    (repo / ".beads" / "metadata.json").write_text(json.dumps({"dolt_database": "dotfiles"}), encoding="utf-8")
    monkeypatch.setattr("termbud.lib.beads.shutil.which", lambda _name: None)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "no-home")

    assert resolve_prefix(root=repo, cache_path=tmp_path / "cache.json") == "dotfiles"


@pytest.mark.parametrize(
    ("prefix", "text", "expected"),
    [
        ("dotfiles", "Working on dotfiles-g7l and dotfiles-8jv.1 now.", ["dotfiles-g7l", "dotfiles-8jv.1"]),
        (
            "dotfiles",
            "dotfiles-a1b dotfiles-c2d, (dotfiles-e3f.12.3)",
            ["dotfiles-a1b", "dotfiles-c2d", "dotfiles-e3f.12.3"],
        ),
        ("dotfiles", "See `dotfiles-g7l.6`. Duplicate: dotfiles-g7l.6!", ["dotfiles-g7l.6"]),
        ("dotfiles", "\x1b[36mdotfiles-8jv.2\x1b[0m ready", ["dotfiles-8jv.2"]),
        ("dotfiles", "Numeric id dotfiles-123 and short dotfiles-ab", ["dotfiles-123", "dotfiles-ab"]),
        # False positives that must NOT match:
        ("dotfiles", "/path/to/dotfiles-g7l host.dotfiles-g7l my_dotfiles-g7l", []),
        ("dotfiles", "dotfiles-sbx-rules dotfiles-g7l.py dotfiles-a dotfiles-123456789", []),
        ("dotfiles", "other-g7l.1 unrelated-123", []),
        # Regex metacharacters in prefix:
        ("my.proj", "Check my.proj-a1b and ignore myXproj-a1b", ["my.proj-a1b"]),
    ],
)
def test_extract_bead_ids(prefix: str, text: str, expected: list[str]):
    assert extract_bead_ids(text, prefix) == expected


def test_build_bead_id_pattern_rejects_empty_prefix():
    with pytest.raises(ValueError, match="non-empty"):
        build_bead_id_pattern("")


def test_cli_beads_prefix_success(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.delenv("BEADS_ISSUE_PREFIX", raising=False)
    repo = tmp_path / "repo"
    (repo / ".beads").mkdir(parents=True)
    (repo / ".beads" / "config.yaml").write_text('issue-prefix: "demo"\n', encoding="utf-8")

    result = runner.invoke(app, ["beads", "prefix", "--cwd", str(repo)])
    assert result.exit_code == 0
    assert result.stdout.strip() == "demo"


def test_cli_beads_prefix_outside_repo(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    plain = tmp_path / "plain"
    plain.mkdir()
    monkeypatch.setattr(
        "termbud.lib.beads.subprocess.run",
        lambda *_args, **_kwargs: SimpleNamespace(returncode=128, stdout=""),
    )

    result = runner.invoke(app, ["beads", "prefix", "--cwd", str(plain)])
    assert result.exit_code == 1
    assert "not in a Beads repository" in result.stderr


def test_cli_beads_show_watch_and_no_watch(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    repo = tmp_path / "repo"
    (repo / ".beads").mkdir(parents=True)
    seen_cmds: list[list[str]] = []

    monkeypatch.setattr("termbud.cli.beads.resolve_bd_cmd", lambda _root: ["bd"])

    def fake_run(cmd, **kwargs):
        seen_cmds.append(list(cmd))
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr("termbud.cli.beads.subprocess.run", fake_run)

    res_watch = runner.invoke(app, ["beads", "show", "dotfiles-8jv.1", "--cwd", str(repo)])
    assert res_watch.exit_code == 0
    assert seen_cmds[-1] == ["bd", "-C", str(repo.resolve()), "show", "--id=dotfiles-8jv.1", "--watch"]

    res_static = runner.invoke(app, ["beads", "show", "dotfiles-8jv.1", "--no-watch", "--cwd", str(repo)])
    assert res_static.exit_code == 0
    assert seen_cmds[-1] == ["bd", "-C", str(repo.resolve()), "show", "--id=dotfiles-8jv.1"]


def test_cli_beads_show_pager_outputs_static(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    repo = tmp_path / "repo"
    (repo / ".beads").mkdir(parents=True)
    monkeypatch.setattr("termbud.cli.beads.resolve_bd_cmd", lambda _root: ["bd"])

    def fake_run(cmd, **kwargs):
        assert cmd == ["bd", "-C", str(repo.resolve()), "show", "--id=dotfiles-8jv.1"]
        return SimpleNamespace(returncode=0, stdout="Issue body\n", stderr="")

    monkeypatch.setattr("termbud.cli.beads.subprocess.run", fake_run)

    result = runner.invoke(app, ["beads", "show", "dotfiles-8jv.1", "--pager", "--cwd", str(repo)])
    assert result.exit_code == 0
    assert "Issue body" in result.stdout


def test_cli_beads_show_missing_bd(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    repo = tmp_path / "repo"
    (repo / ".beads").mkdir(parents=True)
    monkeypatch.setattr("termbud.cli.beads.resolve_bd_cmd", lambda _root: None)

    result = runner.invoke(app, ["beads", "show", "dotfiles-8jv.1", "--cwd", str(repo)])
    assert result.exit_code == 1
    assert "bd not found" in result.stderr
