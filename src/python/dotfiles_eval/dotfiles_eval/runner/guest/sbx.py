"""Docker Sandboxes (SBX) guest with no host mount."""

import json
from pathlib import Path
from typing import override

from inspect_ai.util import sandboxenv

from dotfiles_eval.record import DeniedRequest
from dotfiles_eval.runner.guest.base import GUEST_ROOT, GUEST_WORKSPACE, GuestConfig, GuestEnvironment

SBX = ["sbx", "--no-input"]


class SbxConfig(GuestConfig):
    # The SBX agent, which selects the image and the host login that SBX supplies.
    agent: str
    # A directory with an SBX mixin kit.
    kit: str | None = None
    network: bool = True


@sandboxenv("sbx")
class SbxEnvironment(GuestEnvironment[SbxConfig]):
    boundary = "sbx"
    config_type = SbxConfig
    evidence_name = "sbx-policy-log.json"
    unavailable_codes = frozenset({125})

    @override
    def version_argv(self) -> list[str]:
        return [*SBX, "version"]

    @override
    def create_argv(self) -> list[str]:
        # No workspace path, so SBX mounts nothing from the host.
        kit = [] if self.config.kit is None else ["--kit", self.config.kit]
        return [*SBX, "create", self.config.agent, "--name", self.name, "--skills", "off", "--no-progress", *kit]

    @override
    def exec_argv(self, cmd: list[str], *, cwd: str | None, env: dict[str, str], stdin: bool) -> list[str]:
        options = ["-i"] if stdin else []
        options += ["-w", cwd] if cwd is not None else []
        options += [part for name, value in env.items() for part in ("-e", f"{name}={value}")]
        return [*SBX, "exec", *options, self.name, *cmd]

    @override
    def delete_argv(self) -> list[str]:
        return [*SBX, "rm", "--force", self.name]

    @override
    def list_argv(self) -> list[str]:
        return [*SBX, "ls", "--quiet"]

    @override
    def evidence_argv(self) -> list[str]:
        return [*SBX, "policy", "log", self.name, "--json"]

    @override
    def parse_denied(self, data: bytes) -> list[DeniedRequest] | None:
        log = json.loads(data)
        if not isinstance(log, dict) or "blocked" not in log:
            return None
        return [
            DeniedRequest(host=entry["host"], reason=entry.get("reason"), count=entry.get("count"))
            for entry in log["blocked"] or []
            if isinstance(entry, dict) and "host" in entry
        ]

    @override
    async def upload(self, workspace: Path) -> None:
        if not self.config.network:
            # A kit can need the network while SBX creates the guest, so deny it here, before the files arrive.
            await self.checked([*SBX, "policy", "deny", "network", "--sandbox", self.name, "**"])
        await self.checked(self.exec_argv(["mkdir", "-p", GUEST_ROOT], cwd=None, env={}, stdin=False))
        await self.checked([*SBX, "cp", str(workspace), f"{self.name}:{GUEST_ROOT}/"])
        # `sbx cp` keeps the host user ID, which can differ from the agent user.
        await self.checked([*SBX, "exec", "-u", "root", self.name, "chown", "-R", "agent:agent", GUEST_ROOT])

    @override
    async def download(self, directory: Path) -> None:
        await self.checked([*SBX, "cp", f"{self.name}:{GUEST_WORKSPACE}", str(directory / "workspace")])
