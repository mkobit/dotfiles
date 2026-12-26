"""Run an agent process on the host, and kill it and its children when the run stops."""

import os
import signal
import subprocess
from contextlib import suppress
from pathlib import Path
from threading import Event, Lock
from typing import BinaryIO

_lock = Lock()
_running: set[subprocess.Popen[bytes]] = set()
_stopped = Event()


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
    """Run the agent to its end and return the exit status. A timeout kills it and its children.

    The agent gets its own session, so Ctrl-C reaches only this process, which then stops the agent.
    It has no terminal and does not get the input of this process, so it cannot prompt or wait for the user.
    """
    stdin = subprocess.DEVNULL if input is None else subprocess.PIPE
    with _lock:
        if _stopped.is_set():
            raise RuntimeError("The run stopped before the agent started")
        process = subprocess.Popen(
            command, cwd=cwd, env=env, stdin=stdin, stdout=stdout, stderr=stderr, start_new_session=True
        )
        _running.add(process)
    with process:
        try:
            process.communicate(input, timeout=timeout)
        except BaseException:
            _kill(process)
            raise
        finally:
            with _lock:
                _running.discard(process)
        return process.returncode


def stop_agents() -> None:
    """Kill the agents and let no other agent start in this process.

    They run in threads, which a cancel cannot stop, and the program waits for the threads.
    """
    with _lock:
        _stopped.set()
        _kill(*_running)


def _kill(*processes: subprocess.Popen[bytes]) -> None:
    children: list[int] = []
    try:
        # Codex starts commands in their own process groups. Find them first, because a killed parent loses its children.
        children = _descendants({process.pid for process in processes})
    finally:
        # A second Ctrl-C can stop the search. It must not stop the kill.
        for process in processes:
            # The system can use the ID of an ended process again.
            if os.name == "posix" and process.poll() is None:
                with suppress(ProcessLookupError, PermissionError):
                    os.killpg(process.pid, signal.SIGKILL)
            process.kill()
        for pid in children:
            with suppress(ProcessLookupError, PermissionError):
                os.kill(pid, signal.SIGKILL)


def _descendants(roots: set[int]) -> list[int]:
    """Return the IDs of the child processes at all levels, or none if the system cannot list them."""
    if os.name != "posix":
        return []
    try:
        listed = subprocess.run(
            ["ps", "-A", "-o", "pid=,ppid="],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
            start_new_session=True,
        ).stdout
    except OSError, subprocess.SubprocessError:
        return []
    children: dict[int, list[int]] = {}
    for line in listed.splitlines():
        ids = line.split()
        if len(ids) == 2 and all(value.isdecimal() for value in ids):
            children.setdefault(int(ids[1]), []).append(int(ids[0]))
    found = list(roots)
    for pid in found:
        found += children.get(pid, [])
    return found[len(roots) :]
