"""Replace commands in a guest with stubs that record each call.

A stub is not a boundary, because an agent can use a full path or a direct API call. The guest is the boundary.
"""

import json
from pathlib import Path
from typing import Any

from dotfiles_eval.record import MockCall
from dotfiles_eval.runner.guest.base import GUEST_ROOT, GuestEnvironment, GuestError
from dotfiles_eval.schema import Mock

MOCK_ROOT = f"{GUEST_ROOT}/mocks"
CALLS_NAME = "calls.jsonl"
STUB = Path(__file__).with_name("mock_command.py")


async def install(guest: GuestEnvironment[Any], mocks: list[Mock]) -> None:
    """Add a stub for each command, and put the stubs first on the `PATH` of the agent."""
    await guest.write_file(f"{MOCK_ROOT}/mocks.json", json.dumps([mock.model_dump() for mock in mocks]))
    await guest.write_file(f"{MOCK_ROOT}/{CALLS_NAME}", "")
    for command in sorted({mock.command for mock in mocks}):
        path = f"{MOCK_ROOT}/bin/{command}"
        await guest.write_file(path, STUB.read_text(encoding="utf-8"))
        done = await guest.command(["chmod", "755", path], login_shell=False)
        if done.code:
            raise GuestError(f"Cannot make {path} executable in {guest.name}")
    guest.agent_prefix = ["sh", "-c", 'PATH="$0:$PATH" exec "$@"', f"{MOCK_ROOT}/bin"]


async def collect(guest: GuestEnvironment[Any], run_dir: Path) -> list[MockCall]:
    """Save the calls in the run directory and return them. The guest content is untrusted."""
    done = await guest.command(["cat", f"{MOCK_ROOT}/{CALLS_NAME}"], login_shell=False)
    if done.code:
        raise GuestError(f"Cannot read the calls to mocked commands from {guest.name}")
    try:
        calls = [MockCall.model_validate_json(line) for line in done.stdout.splitlines()]
    except ValueError as error:
        raise GuestError(f"The calls to mocked commands from {guest.name} are not valid: {error}") from error
    (run_dir / CALLS_NAME).write_bytes(done.stdout)
    return calls
