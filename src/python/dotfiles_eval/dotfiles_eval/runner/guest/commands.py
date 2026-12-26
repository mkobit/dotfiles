"""Run the commands of `guest-command` checks on untrusted files.

The commands and the files come from an agent, so they run only in a new guest with no login and no network.
The guest gets a copy of the final workspace. The files that the other checks read do not change.
"""

import json
import re
from pathlib import Path

from dotfiles_eval.runner.guest.base import GUEST_ROOT, GUEST_WORKSPACE, GuestError
from dotfiles_eval.runner.guest.openshell import OpenShellConfig, OpenShellEnvironment

DIRECTORY = "guest-commands"
RESULTS_NAME = "results.jsonl"
TIMEOUT = 60
# The guest stops the command. If the guest itself does not answer, the host stops waiting later.
GUEST_MARGIN = 60
MAX_OUTPUT = 65536
MAX_ERRORS = 4096
# `timeout` gives 124, or 137 if it had to kill the command.
STOPPED = frozenset({124, 137})
# The exit status of `openshell sandbox exec` does not show if the command or the guest failed, so print it.
# A new home keeps the config of the image out of the result.
RUN = f"""\
root=$1 limit=$3
mkdir -p "$root/home" && cd "$2" || exit 1
shift 3
case $1 in
  */*) ;;
  *) command -v "$1" >/dev/null || {{ echo "the guest does not have $1" >&2; exit 1; }} ;;
esac
HOME=$root/home
export HOME
timeout -k 5 "$limit" "$@" >"$root/stdout" 2>"$root/stderr" </dev/null
code=$?
head -c {MAX_OUTPUT} "$root/stdout"
tail -c {MAX_ERRORS} "$root/stderr" >&2
printf '\\nexit-status %s\\n' "$code"
"""
STATUS = re.compile(rb"\nexit-status (\d+)\n\Z")


async def run_commands(config: OpenShellConfig, commands: list[list[str]], trial_dir: Path) -> None:
    """Run the commands in order in one guest. Save the results for the check engine in the trial directory.

    A stopped command can leave processes, so the commands after it get a new guest.
    """
    if config.provider is not None:
        raise ValueError("The guest for command checks must not have a login")
    directory = trial_dir / DIRECTORY
    directory.mkdir()
    config = config.model_copy(update={"run_dir": str(trial_dir)})
    results: list[dict[str, object]] = []
    while len(results) < len(commands):
        # The number of its first command names the directory with the log of a guest.
        evidence = directory / str(len(results) + 1)
        evidence.mkdir()
        async with OpenShellEnvironment.opened(config, evidence) as guest:
            for command in commands[len(results) :]:
                # Each command has its own output files, so a background process cannot write to those of a later one.
                results.append(await _run(guest, command, f"{GUEST_ROOT}/commands/{len(results) + 1}"))
                if results[-1]["exit_code"] is None:
                    break
    lines = [json.dumps(result) + "\n" for result in results]
    (directory / RESULTS_NAME).write_text("".join(lines), encoding="utf-8")


async def _run(guest: OpenShellEnvironment, command: list[str], root: str) -> dict[str, object]:
    argv = ["sh", "-c", RUN, "sh", root, GUEST_WORKSPACE, str(TIMEOUT), *command]
    try:
        # A command can write directly to the output of the script, so the host also limits it.
        done = await guest.command(argv, timeout=TIMEOUT + GUEST_MARGIN, limit=2 * MAX_OUTPUT)
    except TimeoutError as error:
        raise GuestError(f"{guest.name} did not answer in {TIMEOUT + GUEST_MARGIN} seconds") from error
    errors = done.stderr.decode(errors="replace")
    status = STATUS.search(done.stdout)
    if done.code or status is None:
        raise GuestError(f"Cannot run a command check in {guest.name}: {errors.strip()}")
    code = int(status[1])
    return {
        "run": command,
        "exit_code": None if code in STOPPED else code,
        "stdout": done.stdout[: status.start()].decode(errors="replace"),
        "stderr": errors,
    }
