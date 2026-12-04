"""Check private Git snapshot scope and returned bundle verification with real Git."""

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "src/openshell/tools/sidekick.py"
spec = importlib.util.spec_from_file_location("openshell_sidekick", SCRIPT)
assert spec is not None and spec.loader is not None
sidekick = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sidekick)


def commit(repo: Path, message: str) -> str:
    sidekick.git(repo, "add", "--all")
    sidekick.git(
        repo, "-c", "user.name=Sidekick Test", "-c", "user.email=test@example.invalid", "commit", "-qm", message
    )
    return sidekick.git_output(repo, "rev-parse", "HEAD")


@pytest.fixture
def snapshot(tmp_path: Path) -> tuple[Path, Path, str, dict]:
    source = tmp_path / "private"
    source.mkdir()
    sidekick.git(source, "init", "-q", "--template=")
    (source / "old-private.txt").write_text("Private history\n")
    commit(source, "Private history")
    (source / "old-private.txt").unlink()
    (source / "private.txt").write_text("Private tracked data\n")
    (source / "fixture data").mkdir()
    (source / "fixture data/base.txt").write_text("Sample fixture\n")
    (source / "filename.txt").write_text("Selected file\n")
    source_commit = commit(source, "Reviewed source")
    (source / "not-tracked").write_text("Untracked data\n")
    directory = tmp_path / "state"
    directory.mkdir()
    base, object_format, scopes = sidekick.create_snapshot(
        source, source_commit, ["fixture data", "filename.txt"], directory / "snapshot.git", directory / "source.bundle"
    )
    guest = tmp_path / "guest"
    sidekick.git(tmp_path, "clone", "-q", "--no-checkout", str(directory / "source.bundle"), "guest")
    sidekick.git(guest, "checkout", "-q", "--detach", base)
    return directory, guest, source_commit, {"base": base, "object_format": object_format, "scopes": scopes}


def verify(
    directory: Path,
    guest: Path,
    tmp_path: Path,
    state: dict,
) -> tuple[str, Path, Path]:
    incoming = tmp_path / "incoming.bundle"
    patch = tmp_path / "result.patch"
    verified = tmp_path / "result.bundle"
    sidekick.git(guest, "bundle", "create", str(incoming), "HEAD", "^" + state["base"])
    result = sidekick.verify_result(directory, incoming, state, patch, verified)
    return result, patch, verified


def test_snapshot_and_bundle_are_limited_to_selected_paths(snapshot, tmp_path: Path) -> None:
    directory, guest, source_commit, state = snapshot
    assert sidekick.git_output(guest, "rev-list", "--all").splitlines() == [state["base"]]
    assert state["base"] != source_commit
    assert sidekick.git_output(guest, "ls-tree", "-r", "--name-only", "HEAD").splitlines() == [
        "filename.txt",
        "fixture data/base.txt",
    ]
    (guest / "fixture data/new.txt").write_text("New fixture\n")
    expected = commit(guest, "Add fixture")
    result, patch, bundle = verify(directory, guest, tmp_path, state)
    assert result == expected
    assert sidekick.git_output(guest, "bundle", "list-heads", str(bundle)) == f"{expected} HEAD"
    assert "+New fixture" in patch.read_text()


@pytest.mark.parametrize("escape", ["unrelated.txt", "filename.txt/replacement.txt"])
def test_collect_rejects_out_of_scope_intermediate_commits(snapshot, tmp_path: Path, escape: str) -> None:
    directory, guest, _, state = snapshot
    file = guest / escape
    if file.parent != guest:
        file.parent.unlink()
        file.parent.mkdir()
    file.write_text("Private patch content\n")
    commit(guest, "Add unapproved file")
    sidekick.git(guest, "restore", "--source", state["base"], "--staged", "--worktree", "--", ".")
    # End with an in-scope diff so checking only the final tree would miss the earlier change.
    (guest / "fixture data/base.txt").write_text("Updated fixture\n")
    commit(guest, "Restore approval scope and update fixture")
    with pytest.raises(ValueError, match="outside the selected scope"):
        verify(directory, guest, tmp_path, state)


def test_snapshot_rejects_symlinks(tmp_path: Path) -> None:
    sidekick.git(tmp_path, "init", "-q", "--template=")
    (tmp_path / "link").symlink_to("private.txt")
    source = commit(tmp_path, "Add symbolic link")
    with pytest.raises(ValueError, match="Unsupported Git entry"):
        sidekick.create_snapshot(tmp_path, source, ["link"], tmp_path / "snapshot.git", tmp_path / "source.bundle")


def test_collect_rejects_a_rebased_snapshot_without_the_reviewed_base(snapshot, tmp_path: Path) -> None:
    directory, _, _, state = snapshot
    outsider = tmp_path / "outsider"
    outsider.mkdir()
    sidekick.git(outsider, "init", "-q", "--template=")
    (outsider / "filename.txt").write_text("Unrelated history\n")
    commit(outsider, "Unrelated root")
    bundle = tmp_path / "incoming.bundle"
    patch = tmp_path / "result.patch"
    verified = tmp_path / "result.bundle"
    sidekick.git(outsider, "bundle", "create", str(bundle), "HEAD")
    with pytest.raises(ValueError, match="linear series from the recorded snapshot"):
        sidekick.verify_result(directory, bundle, state, patch, verified)
    assert not patch.exists()
    assert not verified.exists()
