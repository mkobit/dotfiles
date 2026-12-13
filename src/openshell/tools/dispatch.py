#!/usr/bin/env python3
"""Queue a scoped task and run it in a verified OpenShell 0.1.12 guest."""

import argparse
import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

ROOT = Path.home() / ".local/state/openshell-dispatch"
CONFIG = Path.home() / ".config/openshell/dispatch.json"
TOOLS = Path(__file__).resolve().parent
GATEWAY = "openshell-microvm"
CHECKOUT = "/tmp/dispatch-code"
PROGRESS = "/tmp/openshell-delivery/progress.json"
CODEX = "/sandbox/.local/lib/codex/bin/codex"
SHA = r"[0-9a-f]{40}"
TASK_ID = r"od-[0-9a-f]{12}"
REPO = r"[A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9][A-Za-z0-9_.-]*"
ATTEMPTS = 2
MAX_ARTIFACT = 16 * 1024 * 1024


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_text())


def save(path, value):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
        file = Path(temporary.name)
        try:
            temporary.write((json.dumps(value, indent=2) + "\n").encode())
            temporary.flush()
            os.fsync(temporary.fileno())
            file.replace(path)
        finally:
            file.unlink(missing_ok=True)


def command(argv, *, timeout=60, data=None, limit=MAX_ARTIFACT):
    env = {key: os.environ[key] for key in ("HOME", "USER", "LANG", "XDG_CONFIG_HOME",
                                           "XDG_RUNTIME_DIR") if key in os.environ}
    env.update(PATH="/usr/local/bin:/usr/bin:/bin:" + str(Path.home() / ".local/bin"),
               GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL="/dev/null", GIT_TERMINAL_PROMPT="0")
    with tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as errors:
        result = subprocess.run(argv, input=data if data is not None else b"",
                                stdout=output, stderr=errors, env=env, timeout=timeout, check=False)
        if result.returncode:
            errors.seek(max(0, errors.tell() - 2048))
            raise RuntimeError(f"{Path(argv[0]).name} exited {result.returncode}: "
                               f"{errors.read(2048).decode(errors='replace')!r}")
        require(output.tell() <= limit, "Command output exceeded the artifact limit")
        output.seek(0)
        return output.read()


def openshell(*args, **kwargs):
    return command(["openshell", "-g", GATEWAY, "--workspace", "default", *args], **kwargs)


def guest(name, *args, **kwargs):
    return openshell("sandbox", "exec", "--no-tty", "--no-login-shell", name, "--", *args, **kwargs)


def verify_guest(name, project, directory):
    """Require the enrolled effective policy and its admission on this guest."""
    info = json.loads(openshell("sandbox", "get", name, "-o", "json"))
    effective = json.loads(openshell("policy", "get", "--full", "-o", "json", name))
    admission = info["configuration_admission"]
    require(info["name"] == name and info["labels"]["dispatch"] == name[:15]
            and info["phase"] == "Ready" and effective["sandbox"] == name
            and admission["state"] == "accepted"
            and admission["policy_hash"] == effective["hash"] == project["policy_hash"]
            and admission["config_revision"] == effective["config_revision"]
            and info["policy"] == effective["policy"], "Live policy admission failed")
    policy = effective["policy"]
    fs = policy["filesystem_policy"]
    require(fs.get("include_workdir") is False and set(fs["read_write"]) == {"/tmp", "/dev/null"}
            and policy["landlock"]["compatibility"] == "hard_requirement",
            "Guest filesystem policy failed")
    identity = directory / f"{name}.guest-id"
    if identity.exists():
        require(identity.read_text() == info["id"], "Guest identity changed")
    else:
        identity.write_text(info["id"])
    save(directory / f"{name}.policy.json", effective)


def boundary_probe(name):
    guest(name, "/bin/sh", "-ec", """
      test ! -e /var/run/docker.sock
      test -z "${SSH_AUTH_SOCK:-}${GH_TOKEN:-}${GITHUB_TOKEN:-}"
      test ! -e /sandbox/.ssh
      if touch /sandbox/.dispatch-write-test 2>/dev/null; then exit 1; fi
      test -w /tmp
    """)


def checkpoint(directory, name, phase):
    path = directory / ("checkpoint.json" if phase == "initial" else "resume-checkpoint.json")
    progress = directory / f"{phase}-progress.json"
    progress.write_bytes(guest(name, "/usr/bin/head", "-c", "65537",
                                                     PROGRESS, limit=65536))
    command([sys.executable, str(TOOLS / "task-checkpoint.py"), "save",
             "--task", str(directory / "task.json"), "--progress", str(progress),
             "--checkpoint", str(path)])
    prompt = command([sys.executable, str(TOOLS / "task-checkpoint.py"), "prompt",
                      "--checkpoint", str(path)])
    require(read(path)["task"] == read(directory / "task.json"), "Checkpoint task changed")
    return prompt


def project_for(args, projects):
    if args.project:
        return args.project
    remote = command(["git", "config", "--local", "--get", "remote.origin.url"]).decode().strip()
    match = re.fullmatch(r"(?:https://github\.com/|git@github\.com:)(" + REPO + r")", remote.removesuffix(".git"))
    require(match is not None, "Current checkout has no supported GitHub origin")
    for name, project in projects.items():
        if project["repo"] == match[1]:
            return name
    raise ValueError("Current checkout is outside the project catalog")


def submit(args, projects):
    name = project_for(args, projects)
    require(name in projects, "Project is outside the catalog")
    project = projects[name]
    require(project["model"] in {"gpt-6-luna", "gpt-5.6-luna"}
            and re.fullmatch(r"[0-9a-f]{64}", project["policy_hash"]),
            "Enrollment must pin Luna and an effective policy hash")
    require(re.fullmatch(REPO, project["repo"]) and re.fullmatch(SHA, project["base"]),
            "Enrollment has an invalid repository or reviewed base")
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", args.issue)
            and 0 < len(args.objective.strip()) <= 4000, "Invalid issue or objective")
    identifier = "od-" + uuid.uuid4().hex[:12]
    directory = ROOT / identifier
    directory.mkdir(mode=0o700)
    save(directory / "task.json", dict(repo=project["repo"], base=project["base"],
         issue=args.issue, objective=args.objective, checks=project["checks"], delivery=[]))
    save(directory / "project.json", project)
    save(directory / "status.json", dict(state="queued", attempt=0, project=name))
    print(identifier)


def launch(directory, status, project, task):
    name = f"{directory.name}-{status['attempt']}"
    openshell("sandbox", "create", "--name", name, "--from", project["image"],
              "--policy", project["policy"], "--provider", project["provider"],
              "--no-auto-providers", "--approval-mode", "manual", "--label",
              f"dispatch={directory.name}", "--detach", "--no-tty", "--",
              "/usr/bin/sleep", "86400", timeout=360)
    verify_guest(name, project, directory)
    boundary_probe(name)
    guest(name, "/usr/bin/git", "clone", "--no-checkout",
          f"https://github.com/{task['repo']}.git", CHECKOUT, timeout=180)
    guest(name, "/usr/bin/git", "-C", CHECKOUT, "checkout", "--detach", task["base"])
    return name


def run_task(directory, status, project, decision):
    task = read(directory / "task.json")
    if decision is None:
        status["attempt"] += 1
    status["state"] = "running"
    save(directory / "status.json", status)
    name = f"{directory.name}-{status['attempt']}"
    if decision is None:
        name = launch(directory, status, project, task)
        wait = project.get("decision")
        prompt = ("Perform the assigned task in your current checkout. "
                  "Stay within these paths: " + json.dumps(project["paths"]) + ". "
                  + ("Before editing, save a progress checkpoint and stop for this host decision: "
                     + wait if wait else "") + "\n" + json.dumps(task)).encode()
    else:
        verify_guest(name, project, directory)
        path = directory / "checkpoint.json"
        require(hashlib.sha256(path.read_bytes()).hexdigest() == status["checkpoint"],
                "Saved checkpoint changed")
        prompt = command([sys.executable, str(TOOLS / "task-checkpoint.py"), "prompt",
                          "--checkpoint", str(path)]) + b"\nHost decision: " + decision.encode()
        save(directory / "decision.json", {"answer": decision, "checkpoint": status["checkpoint"]})
        wait = None
    verify_guest(name, project, directory)
    prompt += (
        f"\nWrite progress as JSON to {PROGRESS} with completed (list of strings), "
        "next_step (string), and evidence (list of strings). For a finished change, make one "
        "commit on the declared base and set refs/heads/dispatch-result to it. Write no external changes."
    ).encode()
    guest(name, "/usr/bin/mkdir", "-p", "/tmp/dispatch-codex", "/tmp/openshell-delivery")
    output = guest(name, "/usr/bin/env", "CODEX_HOME=/tmp/dispatch-codex", CODEX,
                   "exec", "--dangerously-bypass-approvals-and-sandbox", "--ignore-user-config",
                   "-m", project["model"], "-C", CHECKOUT, "-", data=prompt, timeout=1800)
    phase = "resume" if decision is not None else "initial"
    (directory / f"attempt-{status['attempt']}-{phase}.log").write_bytes(output)
    checkpoint(directory, name, phase)
    if wait:
        head = guest(name, "/usr/bin/git", "-C", CHECKOUT, "rev-parse", "HEAD").decode().strip()
        clean = guest(name, "/usr/bin/git", "-C", CHECKOUT, "status", "--porcelain")
        require(head == task["base"] and not clean, "Guest changed checkout before the decision")
        status.update(state="blocked", decision=wait, choices=project["choices"],
                      checkpoint=hashlib.sha256((directory / "checkpoint.json").read_bytes()).hexdigest())
    else:
        guest(name, "/usr/bin/git", "-C", CHECKOUT, "bundle", "create", "/tmp/dispatch.bundle",
              "refs/heads/dispatch-result", "^" + task["base"])
        bundle = directory / "result.bundle"
        bundle.write_bytes(guest(name, "/usr/bin/cat", "/tmp/dispatch.bundle"))
        verified = command([sys.executable, str(TOOLS / "dispatch-result.py"), project["base_repo"],
                            task["base"], str(bundle), str(directory / "verified.git"), json.dumps(project["paths"])])
        (directory / "verified.json").write_bytes(verified)
        status["state"] = "complete"
    status.pop("error", None)
    save(directory / "status.json", status)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    add = actions.add_parser("submit")
    add.add_argument("--project")
    add.add_argument("--issue", required=True)
    add.add_argument("--objective", required=True)
    actions.add_parser("list")
    actions.add_parser("run").add_argument("task")
    resolve = actions.add_parser("resolve")
    resolve.add_argument("task")
    resolve.add_argument("--decision", required=True)
    args = parser.parse_args()
    ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
    if args.action == "list":
        for path in sorted(ROOT.glob("od-*/status.json")):
            print(path.parent.name, json.dumps(read(path)), path.parent.as_uri())
        return
    if args.action == "submit":
        submit(args, read(CONFIG))
        return
    require(re.fullmatch(TASK_ID, args.task), "Invalid task ID")
    directory = ROOT / args.task
    with (directory / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        status = read(directory / "status.json")
        project = read(directory / "project.json")
        decision = getattr(args, "decision", None)
        if decision is None:
            require(status["state"] == "queued", "Task is not queued")
        else:
            require(status["state"] == "blocked" and decision in project["choices"],
                    "Decision is outside the enrolled choices or task is not blocked")
        while True:
            try:
                run_task(directory, status, project, decision)
                return
            except (RuntimeError, subprocess.TimeoutExpired) as error:
                (directory / f"attempt-{status['attempt']}-error.txt").write_text(str(error) + "\n")
                if decision is None and status["attempt"] < ATTEMPTS and not (directory / "checkpoint.json").exists():
                    status.update(state="queued", error=str(error))
                    save(directory / "status.json", status)
                    continue
                status.update(state="failed", error=str(error))
                save(directory / "status.json", status)
                raise
            except Exception as error:
                status.update(state="failed", error=str(error))
                save(directory / "status.json", status)
                raise


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, KeyError, subprocess.TimeoutExpired) as error:
        print(f"dispatch: {error}", file=sys.stderr)
        sys.exit(1)
