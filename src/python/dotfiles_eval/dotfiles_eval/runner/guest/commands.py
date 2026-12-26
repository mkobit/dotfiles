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
# The exit status of `openshell sandbox exec` does not show if the command or the guest failed, so print it.
# A new home keeps the config of the image out of the result.
RUN = """\
root=$1
mkdir -p "$root/home" && cd "$2" || exit 1
shift 2
case $1 in
  */*) ;;
  *) command -v "$1" >/dev/null || { echo "the guest does not have $1" >&2; exit 1; } ;;
esac
HOME=$root/home
export HOME
"$@" >"$root/stdout" 2>"$root/stderr" </dev/null
code=$?
head -c 65536 "$root/stdout"
tail -c 4096 "$root/stderr" >&2
printf '\\nexit-status %s\\n' "$code"
"""
STATUS = re.compile(rb"\nexit-status (\d+)\n\Z")


async def run_commands(config: OpenShellConfig, commands: list[list[str]], trial_dir: Path) -> None:
    """Run the commands in order in one guest. Save the results for the check engine in the trial directory."""
    if config.provider is not None:
        raise ValueError("The guest for command checks must not have a login")
    directory = trial_dir / DIRECTORY
    directory.mkdir()
    lines = []
    config = config.model_copy(update={"run_dir": str(trial_dir)})
    async with OpenShellEnvironment.opened(config, directory) as guest:
        for command in commands:
            result: dict[str, object] = {"run": command, "exit_code": None, "stdout": "", "stderr": ""}
            argv = ["sh", "-c", RUN, "sh", f"{GUEST_ROOT}/commands", GUEST_WORKSPACE, *command]
            try:
                done = await guest.command(argv, timeout=TIMEOUT)
            except TimeoutError:
                pass
            else:
                errors = done.stderr.decode(errors="replace")
                status = STATUS.search(done.stdout)
                if done.code or status is None:
                    raise GuestError(f"Cannot run a command check in {guest.name}: {errors.strip()}")
                output = done.stdout[: status.start()].decode(errors="replace")
                result |= {"exit_code": int(status[1]), "stdout": output, "stderr": errors}
            lines.append(json.dumps(result) + "\n")
    (directory / RESULTS_NAME).write_text("".join(lines), encoding="utf-8")
