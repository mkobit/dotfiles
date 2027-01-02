"""Check the shared regular-file preview used by the fzf pickers."""

import gzip
import io
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

import pytest

PREVIEW = (
    Path(__file__).parents[3] / "src" / "chezmoi" / "dot_local" / "bin" / "dotfiles" / "executable_dotfiles-fzf-preview"
)
pytestmark = [pytest.mark.integration, pytest.mark.skipif(not shutil.which("file"), reason="file is required")]


def preview(path):
    result = subprocess.run(
        [sys.executable, PREVIEW, "--", path.name],
        cwd=path.parent,
        capture_output=True,
        text=True,
        timeout=5,
        check=True,
    )
    assert result.stderr == ""
    return result.stdout


@pytest.mark.parametrize("format_name", ["zip", "tar", "tar:gz"])
def test_content_detection_and_safe_member_names(tmp_path, format_name):
    path = tmp_path / "-renamed 'archive'"
    member = "directory/name\x1b\n.txt"
    if format_name == "zip":
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr(member, b"payload")
    else:
        _, _, compression = format_name.partition(":")
        with tarfile.open(path, f"w:{compression}") as archive:
            info = tarfile.TarInfo(member)
            info.size = 7
            archive.addfile(info, io.BytesIO(b"payload"))

    assert preview(path) == "└── directory\n    └── name\\x1b\\n.txt\n"
    assert list(tmp_path.iterdir()) == [path]


def test_plain_gzip_previews_text(tmp_path):
    path = tmp_path / "compressed-data"
    path.write_bytes(gzip.compress(b"Some compressed text\n"))

    assert "Some compressed text" in preview(path)


def test_empty_tar_preview(tmp_path):
    path = tmp_path / "empty.tar"
    with tarfile.open(path, "w"):
        pass

    assert preview(path) == "Empty archive\n"


def test_damaged_gzip_has_a_short_fallback(tmp_path):
    path = tmp_path / "damaged.gz"
    path.write_bytes(gzip.compress(b"content")[:-5])

    assert preview(path).startswith("Could not preview archive (")


def test_archive_listing_is_bounded(tmp_path):
    path = tmp_path / "large.zip"
    with zipfile.ZipFile(path, "w") as archive:
        for i in range(300):
            archive.writestr(f"file-{i:03d}", b"")

    lines = preview(path).splitlines()
    assert lines[0] == "├── file-000"
    assert len(lines) == 201
    assert lines[-1] == "… preview limit reached"
