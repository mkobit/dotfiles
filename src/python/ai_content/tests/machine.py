"""A temporary HOME with fake host commands, for the tests of ``apply`` and ``plan``."""

import json
import sys
from pathlib import Path

from workspace import CLAUDE, PLUGIN, Workspace, marketplace

from ai_content.__main__ import main

FAKE = Path(__file__).with_name("fake_host.py")


class Machine(Workspace):
    def __init__(self, root, capsys):
        super().__init__(root, capsys)
        self.home, self.bin = root / "home", root / "bin"
        self.output = self.home / ".local/share/ai"
        self.home.mkdir()
        self.bin.mkdir()
        for name in ("claude", "codex", "agy"):
            self.command(name)
        self.catalog["marketplaces"]["market"] = {"installation_method": "authored"}
        self.write({"tool/skills/a/SKILL.md": "one"})

    def command(self, name):
        path = self.bin / name
        path.write_text(f'#!/bin/sh\nexec "{sys.executable}" -I -S -B "{FAKE}" {name} "$@"\n')
        path.chmod(0o755)

    def add_upstream(self, name, marketplace_name):
        files = {CLAUDE: marketplace(marketplace_name, [("up", "./up")]), f"up/{PLUGIN}": '{"name": "up"}'}
        self.add(name, files)

    def run(self, command, *extra):
        return main([command, *self.arguments()[1:], "--home", str(self.home), *extra])

    def state(self, host):
        path = self.home / f"{host}.json"
        return json.loads(path.read_text()) if path.exists() else {"marketplaces": {}, "plugins": {}}

    def edit(self, host, change):
        state = self.state(host)
        change(state)
        (self.home / f"{host}.json").write_text(json.dumps(state))

    def add_by_hand(self, host, marketplace="hand", plugin="mine"):
        def change(state):
            state["marketplaces"][marketplace] = {"path": None}
            state["plugins"][f"{plugin}@{marketplace}"] = {"enabled": True, "version": "1"}

        self.edit(host, change)

    def calls(self):
        """Return the changes since the last call."""
        path = self.home / "calls"
        lines = path.read_text().splitlines() if path.exists() else []
        path.write_text("")
        return lines

    def fail(self, *lines):
        (self.home / "fail").write_text("\n".join(lines))

    @property
    def state_file(self):
        return self.home / ".local/state/dotfiles/ai-content.json"

    def records(self):
        return set(json.loads(self.state_file.read_text())["items"])
