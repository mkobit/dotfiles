"""Stage a skill eval from Git and run it with Inspect and Codex."""

import hashlib
import json
import os
import platform
import re
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path
from typing import Annotated

import typer

from dotfiles_eval.grading import load_case, safe_path
from dotfiles_eval.runner import evaluate

app = typer.Typer(add_completion=False)
DEFAULT_CASE = "mise-writing/split-root-tasks"
CODEX_CATALOG = "src/chezmoi/.chezmoidata/bin/codex.toml"
AUTHORED_PLUGINS = "src/chezmoi/dot_local/share/agent-plugins/marketplace/exact_plugins"
CASE_PATH = r"([a-z0-9-]+(?:/[a-z0-9-]+)*)/case[.]toml"


def command(*args: str, cwd: Path | None = None) -> str:
    return subprocess.check_output(args, cwd=cwd, text=True).strip()


def tree(repo: Path, revision: str, directory: str) -> dict[str, str]:
    entries = subprocess.check_output(["git", "ls-tree", "-r", "-z", revision, "--", directory + "/"], cwd=repo)
    result = {}
    for entry in entries.rstrip(b"\0").split(b"\0") if entries else []:
        metadata, name = entry.decode().split("\t", 1)
        result[name] = metadata.split()[0]
    return result


def discover(repo: Path, revision: str) -> dict[str, str]:
    locations = (
        ("evals", rf"evals/{CASE_PATH}"),
        (AUTHORED_PLUGINS, rf"{AUTHORED_PLUGINS}/exact_[^/]+/exact_skills/[.]evals/{CASE_PATH}"),
    )
    cases: dict[str, str] = {}
    for directory, pattern in locations:
        for path, mode in tree(repo, revision, directory).items():
            if mode != "100644" or not (match := re.fullmatch(pattern, path)):
                continue
            case_id = match[1]
            if case_id in cases:
                raise ValueError(f"Duplicate case {case_id!r}: {cases[case_id]}/case.toml and {path}")
            cases[case_id] = path.removesuffix("/case.toml")
    return cases


def stage(
    repo: Path, revision: str, case_id: str, case_dir: str, run: Path, *, runtime: bool = False
) -> dict[str, object]:
    files = {}
    hashes = {}

    def read(source: str) -> bytes:
        data = subprocess.check_output(["git", "show", f"{revision}:{source}"], cwd=repo)
        hashes[source] = hashlib.sha256(data).hexdigest()
        return data

    manifest = read(f"{case_dir}/case.toml")
    case = load_case(manifest)
    (run / "case.toml").write_bytes(manifest)
    (run / "prompt.txt").write_text(case.prompt, encoding="utf-8")
    codex_version = tomllib.loads(read(CODEX_CATALOG).decode())["bin"]["codex"]["version"]
    if runtime:
        files[f"{case_dir}/grade.py"] = "grade_workspace.py"
    else:
        files["src/python/dotfiles_eval/dotfiles_eval/grading.py"] = "grade_workspace.py"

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
        "codex_version": codex_version,
        "inputs_sha256": hashes,
    }


def write_receipt(run: Path, data: dict[str, object]) -> None:
    (run / "provenance.json").write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")


@app.command()
def main(
    rev: Annotated[str, typer.Option(help="Git revision of the case, skill, and Codex pin")] = "HEAD",
    case: Annotated[str, typer.Option(help="Case ID from --list")] = DEFAULT_CASE,
    list_cases: Annotated[bool, typer.Option("--list", help="List cases at the selected revision")] = False,
    stage_only: Annotated[bool, typer.Option("--stage-only", help="Stage inputs without starting the agent")] = False,
    login: Annotated[
        bool, typer.Option("--login", help="Sign in to Codex in the dedicated eval profile and exit")
    ] = False,
    runtime: Annotated[bool, typer.Option("--runtime", help="Run the original Mise runtime pilot")] = False,
) -> None:
    """Stage or run a skill eval with Inspect and Codex."""
    if sum((list_cases, stage_only, login)) > 1:
        raise typer.BadParameter("Use only one of --list, --stage-only, or --login.")
    if runtime and (list_cases or case != DEFAULT_CASE):
        raise typer.BadParameter("Available only for the original task split case.", param_hint="--runtime")

    repo = Path(command("git", "rev-parse", "--show-toplevel"))
    revision = command("git", "rev-parse", "--verify", "--end-of-options", f"{rev}^{{commit}}", cwd=repo)
    try:
        cases = discover(repo, revision)
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error
    if list_cases:
        typer.echo("\n".join(sorted(cases)))
        return
    if case not in cases:
        raise typer.BadParameter(f"{case!r} is not present at {revision}; use --list.", param_hint="--case")

    scratch = repo / ".scratch"
    scratch.mkdir(mode=0o700, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="skill-eval.", dir=scratch))
    print(f"Eval files: {run}", flush=True)
    data = stage(repo, revision, case, cases[case], run, runtime=runtime)
    data["wrapper_sha256"] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    write_receipt(run, data)
    if stage_only:
        return

    codex_version = command("codex", "--version").removeprefix("codex-cli ")
    data["codex_version_actual"] = codex_version
    if codex_version != data["codex_version"]:
        print(
            f"Warning: revision pins Codex {data['codex_version']}; found {codex_version}",
            file=sys.stderr,
        )
    data["runner_sha256"] = hashlib.sha256(Path(__file__).with_name("runner.py").read_bytes()).hexdigest()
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
    }
    for name in ("OPENAI_API_KEY", "CODEX_API_KEY"):
        env.pop(name, None)
    if login:
        raise typer.Exit(subprocess.run(["codex", "login"], cwd=run, env=env, check=False).returncode)

    raise typer.Exit(evaluate(run, case, revision, env, runtime=runtime))


def entrypoint() -> None:
    try:
        app()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        raise SystemExit(str(error)) from error
