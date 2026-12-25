import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest


@pytest.fixture
def socket_dir() -> Iterator[Path]:
    """Give a short directory. macOS limits a Unix socket path to 104 bytes, and `tmp_path` can be longer."""
    with tempfile.TemporaryDirectory(prefix="tb-", dir="/tmp") as directory:
        yield Path(directory)
