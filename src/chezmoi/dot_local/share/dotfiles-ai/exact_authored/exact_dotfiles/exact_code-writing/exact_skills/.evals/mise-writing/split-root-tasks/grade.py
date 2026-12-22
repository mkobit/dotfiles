"""Check the final state of the synthetic Mise fixture."""

import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path
from typing import Any


def require(condition: bool, reason: str) -> None:
    if not condition:
        raise SystemExit(reason)


def read_config(path: Path) -> dict[str, Any]:
    return tomllib.loads(path.read_text(encoding="utf-8"))


def grade(workspace: Path) -> None:
    root_config = workspace / "mise.toml"
    config = read_config(root_config)
    require(not config.get("tasks"), "Root mise.toml still defines tasks")
    require(config.get("env", {}).get("DEMO_PROJECT") == "sample-catalog", "Shared setting changed")
    groups = (("check", "check:format", b"format-ok\n"), ("build", "build:preview", b"preview-ok\n"))
    configs = [root_config]
    for group, task, _ in groups:
        path = workspace / ".mise" / "conf.d" / f"{group}.toml"
        require(set(read_config(path).get("tasks", {})) == {task}, f"Wrong tasks in {path.name}")
        configs.append(path)

    mise = shutil.which("mise")
    if mise is None:
        print("Install Mise and put it on PATH", file=sys.stderr)
        raise SystemExit(2)

    with tempfile.TemporaryDirectory(prefix=".mise-config-", dir=workspace) as scratch:
        env = {
            "HOME": scratch,
            "PATH": os.environ["PATH"],
            "MISE_CEILING_PATHS": str(workspace.parent),
            "MISE_OFFLINE": "1",
        }

        def run(*args: str) -> bytes:
            return subprocess.run(
                [mise, *args], cwd=workspace, env=env, check=True, capture_output=True, timeout=10
            ).stdout

        for path in configs:
            run("trust", "--quiet", str(path))
        for _, task, expected in groups:
            require(run("run", "--quiet", task) == expected, f"Wrong output from {task}")
        require(run("exec", "--", "printenv", "DEMO_PROJECT") == b"sample-catalog\n", "Wrong environment")
    print("Task groups, task output, and shared setting passed")


if __name__ == "__main__":
    try:
        grade(Path(sys.argv[1]).resolve())
    except subprocess.CalledProcessError as error:
        raise SystemExit(error.stderr.decode(errors="replace").strip()) from error
    except (OSError, ValueError) as error:
        raise SystemExit(str(error)) from error
