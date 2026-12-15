"""Stage a skill eval from Git and run it with locked npm dependencies."""

import hashlib
import json
import os
import platform
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Annotated

import typer

from dotfiles_eval.grading import Skill, load_case, safe_path

app = typer.Typer(add_completion=False)
TOOLS = "evals/tools"
DEFAULT_CASE = "mise-writing/split-root-tasks"
RUNTIME_SKILL = (
    "src/chezmoi/dot_local/share/agent-plugins/marketplace/"
    "exact_plugins/exact_code-writing/exact_skills/exact_mise-writing"
)


def command(*args: str, cwd: Path | None = None) -> str:
    return subprocess.check_output(args, cwd=cwd, text=True).strip()


def tree(repo: Path, revision: str, directory: str) -> dict[str, str]:
    entries = subprocess.check_output(["git", "ls-tree", "-r", "-z", revision, "--", directory + "/"], cwd=repo)
    result = {}
    for entry in entries.rstrip(b"\0").split(b"\0") if entries else []:
        metadata, name = entry.decode().split("\t", 1)
        result[name] = metadata.split()[0]
    return result


def discover(repo: Path, revision: str) -> list[str]:
    return sorted(
        match[1]
        for name, mode in tree(repo, revision, "evals").items()
        if mode == "100644" and (match := re.fullmatch(r"evals/([a-z0-9-]+(?:/[a-z0-9-]+)*)/case[.]toml", name))
    )


def stage(repo: Path, revision: str, case_id: str, run: Path, *, runtime: bool = False) -> dict:
    files = {}
    hashes = {}

    def read(source: str) -> bytes:
        data = subprocess.check_output(["git", "show", f"{revision}:{source}"], cwd=repo)
        hashes[source] = hashlib.sha256(data).hexdigest()
        return data

    case_dir = f"evals/{case_id}"
    config_dir = case_dir if runtime else TOOLS
    for name in ("check-workspace.cjs", "promptfooconfig.yaml"):
        files[f"{config_dir}/{name}"] = name
    for name in ("package.json", "package-lock.json"):
        files[f"{TOOLS}/{name}"] = name

    if runtime:
        skill = Skill(name="mise-writing", source=RUNTIME_SKILL)
        files[f"{case_dir}/grade.py"] = "grade.py"
    else:
        files["src/python/dotfiles_eval/dotfiles_eval/grading.py"] = "grade_workspace.py"
        manifest = read(f"{case_dir}/case.toml")
        case = load_case(manifest)
        (run / "case.toml").write_bytes(manifest)
        (run / "prompt.txt").write_text(case.prompt, encoding="utf-8")
        skill = case.skill

    workspace = f"{case_dir}/workspace"
    skill_source = skill.source
    if (
        workspace == skill_source
        or workspace.startswith(skill_source + "/")
        or skill_source.startswith(workspace + "/")
    ):
        raise ValueError("The fixture and skill source directories must not overlap")
    fixture = tree(repo, revision, workspace)
    skill_files = tree(repo, revision, skill_source)
    if not fixture or f"{skill_source}/SKILL.md" not in skill_files:
        raise ValueError("The workspace needs fixture files and the skill needs SKILL.md")
    for source, mode in sorted((fixture | skill_files).items()):
        in_fixture = source in fixture
        prefix = workspace if in_fixture else skill_source
        relative = source.removeprefix(prefix + "/")
        if not safe_path(relative) or mode != "100644":
            raise ValueError(f"Expected a regular text file at {source}")
        if in_fixture:
            if relative.split("/", 1)[0] == ".agents":
                raise ValueError(f"Reserved fixture path: {relative}")
        else:
            relative = "/".join(part.removeprefix("exact_") for part in relative.split("/"))
            if not safe_path(relative):
                raise ValueError(f"Invalid skill path after removing source attributes: {source}")
            relative = f".agents/skills/{skill.name}/{relative}"
        target = f"workspace/{relative}"
        if target in files.values():
            raise ValueError(f"Duplicate workspace path: {relative}")
        files[source] = target

    for source, destination in files.items():
        data = read(source)
        if destination.startswith("workspace/") and ("\0" in data.decode()):
            raise ValueError(f"Expected text in {source}")
        target = run / destination
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    return {
        "case": case_id,
        "revision": revision,
        "checks": "runtime" if runtime else "portable",
        "inputs_sha256": hashes,
    }


def write_receipt(run: Path, data: dict) -> None:
    (run / "provenance.json").write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")


@app.command()
def main(
    rev: Annotated[str, typer.Option(help="Git revision of the case, skill, and dependency lock")] = "HEAD",
    case: Annotated[str, typer.Option(help="Case ID under evals/")] = DEFAULT_CASE,
    list_cases: Annotated[bool, typer.Option("--list", help="List cases at the selected revision")] = False,
    stage_only: Annotated[bool, typer.Option("--stage-only", help="Stage inputs without installing npm packages")] = False,
    login: Annotated[bool, typer.Option("--login", help="Sign in to Codex in the dedicated eval profile and exit")] = False,
    runtime: Annotated[bool, typer.Option("--runtime", help="Run the original Mise runtime pilot")] = False,
) -> None:
    """Stage or run a skill eval with locked npm dependencies."""
    if sum((list_cases, stage_only, login)) > 1:
        raise typer.BadParameter("Use only one of --list, --stage-only, or --login.")
    if runtime and (list_cases or case != DEFAULT_CASE):
        raise typer.BadParameter("Available only for the original task split case.", param_hint="--runtime")

    repo = Path(command("git", "rev-parse", "--show-toplevel"))
    revision = command("git", "rev-parse", "--verify", "--end-of-options", f"{rev}^{{commit}}", cwd=repo)
    cases = discover(repo, revision)
    if list_cases:
        typer.echo("\n".join(cases))
        return
    if not runtime and case not in cases:
        raise typer.BadParameter(f"{case!r} is not present at {revision}; use --list.", param_hint="--case")

    scratch = repo / ".scratch"
    scratch.mkdir(mode=0o700, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="skill-eval.", dir=scratch))
    print(f"Eval files: {run}", flush=True)
    data = stage(repo, revision, case, run, runtime=runtime)
    data["wrapper_sha256"] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    write_receipt(run, data)
    if stage_only:
        return

    engines = json.loads((run / "package.json").read_text(encoding="utf-8"))["engines"]
    for tool in ("node", "npm"):
        version = command(tool, "--version").removeprefix("v")
        if version != engines[tool]:
            raise SystemExit(f"Use {tool} {engines[tool]} for this case; found {version}")
        data[tool] = version
    data["platform"] = {"os": platform.system(), "machine": platform.machine()}
    data["python"] = command(sys.executable, "--version")
    if runtime:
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
        "SKILL_EVAL_PYTHON": sys.executable,
    }
    for name in ("OPENAI_API_KEY", "CODEX_API_KEY"):
        env.pop(name, None)
    subprocess.run(["npm", "ci", "--no-audit", "--no-fund"], cwd=run, env=env, check=True)
    if login:
        argv = ["./node_modules/.bin/codex", "login"]
    else:
        argv = [
            "./node_modules/.bin/promptfoo",
            "eval",
            "-c",
            "promptfooconfig.yaml",
            "--no-cache",
            "--max-concurrency",
            "1",
            "-o",
            "results.json",
        ]
    raise typer.Exit(subprocess.run(argv, cwd=run, env=env, check=False).returncode)


def entrypoint() -> None:
    try:
        app()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        raise SystemExit(str(error)) from error
