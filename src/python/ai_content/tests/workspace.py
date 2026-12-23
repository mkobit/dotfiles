"""Helpers for the compiler tests: declared content in, host trees out."""

import json
import os
from typing import Any, Dict

from ai_content.__main__ import main
from ai_content.catalog import parse_catalog
from ai_content.compiler import compile_catalog

HOSTS = ["antigravity", "claude", "codex", "cursor"]
CLAUDE = ".claude-plugin/marketplace.json"
CODEX = ".agents/plugins/marketplace.json"
PLUGIN = ".claude-plugin/plugin.json"


def marketplace(name="market", plugins=(("tool", "./"),)):
    return json.dumps({"name": name, "plugins": [{"name": item, "source": source} for item, source in plugins]})


def write_files(root, files):
    """Write text or bytes. A tuple is the target of a link."""
    for path, content in files.items():
        file = root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, tuple):
            file.symlink_to(content[0])
        else:
            file.write_bytes(content if isinstance(content, bytes) else content.encode())


class Workspace:
    def __init__(self, root, capsys):
        self.root, self.capsys = root, capsys
        self.authored, self.sources, self.output = root / "authored", root / "sources", root / "output"
        self.authored.mkdir()
        self.sources.mkdir()
        self.catalog: Dict[str, Any] = {
            "default_hosts": list(HOSTS),
            "marketplaces": {},
            "authored_plugins": {},
            "plugins": {},
        }

    def add(self, source, files, **keys):
        """Declare an upstream source that chezmoi extracted."""
        write_files(self.sources / source, files)
        self.catalog["plugins"][source] = {
            "installation_method": "chezmoi_external",
            "repo": "owner/repo",
            "ref": "a" * 40,
            "sha256": "b" * 64,
            "hosts": ["claude"],
            **keys,
        }

    def write(self, files, marketplace="market"):
        write_files(self.authored / marketplace, files)

    def declare(self, plugin, marketplace="market", **keys):
        self.catalog["authored_plugins"].setdefault(marketplace, {})[plugin] = keys

    def arguments(self, output=None):
        catalog = self.root / "catalog.json"
        catalog.write_text(json.dumps(self.catalog))
        paths = {
            "--catalog": catalog,
            "--sources": self.sources,
            "--authored": self.authored,
            "--output": output or self.output,
        }
        return ["build", *(str(item) for pair in paths.items() for item in pair)]

    def build(self, output=None):
        """Write the trees, and return the packages as <host>/<marketplace> -> plugin -> path."""
        code = main(self.arguments(output))
        assert (code, self.capsys.readouterr().err) == (0, "")
        packages = compile_catalog(parse_catalog(self.catalog), self.sources, self.authored).packages
        return {
            f"{package.host}/{package.marketplace}": {plugin.name: plugin.path for plugin in package.plugins}
            for package in packages
        }

    def error(self):
        """Return the message of a build that must fail before it writes."""
        before = snapshot(self.output)
        assert main(self.arguments()) == 1
        assert snapshot(self.output) == before
        return self.capsys.readouterr().err

    def files(self, path):
        root = self.output / path
        return sorted(item.relative_to(root).as_posix() for item in root.rglob("*") if not item.is_dir())

    def json(self, path):
        return json.loads((self.output / path).read_text(encoding="utf-8"))


def snapshot(root):
    """Return the mode and the content of each path."""
    return {
        path.relative_to(root).as_posix(): (
            oct(path.lstat().st_mode),
            os.readlink(path) if path.is_symlink() else path.read_bytes() if path.is_file() else None,
        )
        for path in root.rglob("*")
    }
