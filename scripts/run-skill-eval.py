"""Stage a skill eval from Git and run it with locked npm dependencies."""

import argparse
import hashlib
import json
import os
import platform
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CASE = "evals/mise-writing/split-root-tasks"
TOOLS = "evals/tools"
SKILL = (
    "src/chezmoi/dot_local/share/agent-plugins/marketplace/"
    "exact_plugins/exact_code-writing/exact_skills/exact_mise-writing"
)
SKILL_FILES = (
    "SKILL.md",
    "exact_references/exact_config/layout.md",
    "exact_references/exact_config/project.md",
    "exact_references/exact_tasks/execution.md",
    "exact_references/exact_tasks/layout.md",
)


def command(*args: str) -> str:
    return subprocess.check_output(args, cwd=ROOT, text=True).strip()


def stage(ref: str, run: Path) -> dict:
    revision = command("git", "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}")
    files = {
        f"{CASE}/{name}": name
        for name in ("promptfooconfig.yaml", "check-workspace.cjs", "grade.py", "workspace/mise.toml")
    }
    files.update({f"{TOOLS}/{name}": name for name in ("package.json", "package-lock.json")})
    for name in SKILL_FILES:
        relative = "/".join(part.removeprefix("exact_") for part in name.split("/"))
        files[f"{SKILL}/{name}"] = f"workspace/.agents/skills/mise-writing/{relative}"
    hashes = {}
    for source, destination in files.items():
        data = subprocess.check_output(["git", "show", f"{revision}:{source}"], cwd=ROOT)
        target = run / destination
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        hashes[source] = hashlib.sha256(data).hexdigest()
    return {"case": "mise-writing/split-root-tasks", "revision": revision, "inputs_sha256": hashes}


def write_receipt(run: Path, data: dict) -> None:
    (run / "provenance.json").write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rev", default="HEAD", help="Git revision of the case, skill, and dependency lock")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--stage-only", action="store_true", help="Stage pinned inputs without installing or signing in")
    mode.add_argument("--login", action="store_true", help="Sign in to Codex in the dedicated eval profile and exit")
    args = parser.parse_args()

    scratch = ROOT / ".scratch"
    scratch.mkdir(mode=0o700, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="skill-eval.", dir=scratch))
    print(f"Eval files: {run}", flush=True)
    data = stage(args.rev, run)
    data["wrapper_sha256"] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    write_receipt(run, data)
    if args.stage_only:
        return 0

    engines = json.loads((run / "package.json").read_text(encoding="utf-8"))["engines"]
    for tool in ("node", "npm"):
        version = command(tool, "--version").removeprefix("v")
        if version != engines[tool]:
            raise SystemExit(f"Use {tool} {engines[tool]} for this case; found {version}")
        data[tool] = version
    data["platform"] = {"os": platform.system(), "machine": platform.machine()}
    data["python"] = command("python3", "--version")
    data["mise"] = command("mise", "--version")
    write_receipt(run, data)

    (run / "tmp").mkdir()
    profile = scratch / "skill-eval-codex"
    profile.mkdir(mode=0o700, exist_ok=True)
    env = os.environ | {
        "TMPDIR": str(run / "tmp"),
        "CODEX_HOME": str(profile),
        "PROMPTFOO_CONFIG_DIR": str(run / "promptfoo-state"),
        "PROMPTFOO_DISABLE_TELEMETRY": "1",
    }
    for name in ("OPENAI_API_KEY", "CODEX_API_KEY"):
        env.pop(name, None)
    subprocess.run(["npm", "ci", "--no-audit", "--no-fund"], cwd=run, env=env, check=True)
    if args.login:
        return subprocess.run(["./node_modules/.bin/codex", "login"], cwd=run, env=env, check=False).returncode
    return subprocess.run(
        [
            "./node_modules/.bin/promptfoo",
            "eval",
            "-c",
            "promptfooconfig.yaml",
            "--no-cache",
            "--max-concurrency",
            "1",
            "-o",
            "results.json",
        ],
        cwd=run,
        env=env,
        check=False,
    ).returncode


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, subprocess.CalledProcessError) as error:
        raise SystemExit(str(error)) from error
