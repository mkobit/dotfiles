"""Run an agent process on the host, and kill it when the run stops."""

import subprocess
from pathlib import Path
from typing import BinaryIO

_running: set[subprocess.Popen[bytes]] = set()


def run_agent(
    command: list[str],
    *,
    cwd: Path,
    env: dict[str, str],
    stdout: BinaryIO,
    stderr: BinaryIO,
    timeout: float,
    input: bytes | None = None,
) -> int:
    """Run the agent to its end and return the exit status. A timeout kills it."""
    stdin = None if input is None else subprocess.PIPE
    with subprocess.Popen(command, cwd=cwd, env=env, stdin=stdin, stdout=stdout, stderr=stderr) as process:
        _running.add(process)
        try:
            process.communicate(input, timeout=timeout)
        except BaseException:
            process.kill()
            raise
        finally:
            _running.discard(process)
        return process.returncode


def stop_agents() -> None:
    """Kill the agents. They run in threads, which a cancel cannot stop, and the program waits for the threads."""
    for process in list(_running):
        process.kill()
